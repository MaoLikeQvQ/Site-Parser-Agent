"""受控浏览器工具。网页是观察对象，不拥有本地文件或命令执行权限。"""

import ipaddress
import json
import os
import re
import socket
import time
from urllib.parse import urlsplit, urljoin, parse_qsl, urlencode, urlunsplit

from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright, Error as PlaywrightError, TimeoutError as PlaywrightTimeout
from ..schemas import sensitive_parameter


def observed_url(url):
    """观察记录隐藏访问凭据，不改变浏览器实际请求。"""
    parsed = urlsplit(url)
    query = urlencode([(key, "<REDACTED>" if sensitive_parameter(key) else value)
                       for key, value in parse_qsl(parsed.query, keep_blank_values=True)])
    host = parsed.netloc.rsplit("@", 1)[-1]
    return urlunsplit((parsed.scheme, host, parsed.path, query, ""))


def json_sample(value, depth=0):
    """限制样本深度和宽度，隐去账号、凭据等字段。"""
    if depth > 4:
        return "<省略深层数据>"
    if isinstance(value, dict):
        return {key: "<REDACTED>" if sensitive_parameter(key) or key.lower() in {"email", "phone", "account", "user", "userinfo"}
                else json_sample(child, depth + 1) for key, child in list(value.items())[:12]}
    if isinstance(value, list):
        return [json_sample(child, depth + 1) for child in value[:3]]
    if isinstance(value, str):
        return observed_url(value)[:300] if value.startswith(("http://", "https://")) else value[:300]
    return value


def public_url(url: str) -> str:
    parsed = urlsplit(url)
    if (len(url) > 6000 or parsed.scheme not in ("http", "https") or not parsed.hostname
            or parsed.username or parsed.password):
        raise ValueError("只允许无内嵌凭据的公共 HTTP(S) 地址。")
    try:
        addresses = socket.getaddrinfo(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except (OSError, ValueError):
        raise ValueError("网站域名无法解析。") from None
    if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):
        raise ValueError("禁止访问本机、内网、链路本地或保留地址。")
    return url


def playlist_info(body: str):
    lines = body.lstrip("\ufeff").splitlines()
    if not lines or lines[0].strip() != "#EXTM3U":
        return None
    duration = 0.0
    for line in lines:
        if line.startswith("#EXTINF:"):
            try:
                duration += float(line.split(":", 1)[1].split(",")[0])
            except ValueError:
                return None
    return {"duration_seconds": round(duration, 3), "master": "#EXT-X-STREAM-INF" in body,
            "segments": sum(line.startswith("#EXTINF:") for line in lines),
            "endlist": "#EXT-X-ENDLIST" in body, "encrypted": "#EXT-X-KEY" in body}


class BrowserSession:
    """一个任务一个隔离上下文；同一次探索共享站点状态，结束即关闭。"""

    def __enter__(self):
        self.driver = sync_playwright().start()
        try:
            self.browser = self.driver.chromium.launch(
                headless=True, channel=os.getenv("SITE_AGENT_BROWSER_CHANNEL") or None,
                args=["--autoplay-policy=no-user-gesture-required"],
            )
            self.context = self.browser.new_context(accept_downloads=False, service_workers="block")
            self._checked_origins = {}
            self.context.route("**/*", self._route)
            self.page = self.context.new_page()
            self.page.set_default_timeout(8000)
            self.page.set_default_navigation_timeout(25000)
            self.page.on("dialog", lambda dialog: dialog.dismiss())
            self.manifests = []
            self.manifest_segments = {}
            self.segments = []
            self.requests = []
            self.api_requests = []
            self.failures = []
            self.context.on("response", self._response)
            self.context.on("requestfailed", self._failed)
            return self
        except Exception:
            self.driver.stop()
            raise RuntimeError("浏览器无法启动。请安装 Chromium，或配置 SITE_AGENT_BROWSER_CHANNEL=chrome 使用已安装的 Chrome。") from None

    def __exit__(self, *args):
        self.browser.close()
        self.driver.stop()

    def _check_public(self, url):
        parsed = urlsplit(url)
        origin = (parsed.scheme, parsed.netloc)
        # 同一短任务内复用已核对域名，避免每个 JS/分片请求重复阻塞系统 DNS。
        # 缓存包含完整 netloc，带凭据或不同协议的 URL 仍需重新校验。
        checked = self._checked_origins.get(origin, 0)
        if not checked or time.monotonic() - checked > 60:
            public_url(url)
            self._checked_origins[origin] = time.monotonic()

    def _failed(self, request):
        if request.resource_type in ("xhr", "fetch", "document", "media") and len(self.failures) < 20:
            self.failures.append({"url": observed_url(request.url), "error": request.failure})

    def _route(self, route):
        try:
            if route.request.resource_type in ("image", "font") or route.request.method not in ("GET", "HEAD"):
                route.abort()
                return
            # 对重定向后的请求也重新检查目标，不允许站点脚本探测本机服务。
            self._check_public(route.request.url)
            route.continue_()
        except (ValueError, PlaywrightError):
            try:
                route.abort()
            except PlaywrightError:
                pass

    def _response(self, response):
        url = response.url
        content_type = response.headers.get("content-type", "").lower()
        try:
            resource = response.request.resource_type
            if resource in ("xhr", "fetch", "document") and len(self.requests) < 80:
                self.requests.append({"url": observed_url(url), "status": response.status, "type": content_type})
            if resource in ("xhr", "fetch"):
                self._observe_api(response, content_type)
            if response.status not in (200, 206):
                return
            if ".m3u8" in urlsplit(url).path.lower() or "mpegurl" in content_type:
                if len(self.manifests) >= 12 or int(response.headers.get("content-length", "0")) > 1_000_000:
                    return
                body = response.text()
                info = playlist_info(body) if len(body) <= 1_000_000 else None
                if info and not any(m["url"] == url for m in self.manifests):
                    headers = response.request.all_headers()
                    self.manifest_segments[url] = {urljoin(url, line.strip()) for line in body.splitlines()
                                                   if line.strip() and not line.startswith("#")}
                    self.manifests.append({"url": url, "status": response.status, **info,
                                           "frame_url": response.request.frame.url,
                                           "headers": {k: headers[k] for k in ("referer", "origin", "user-agent") if k in headers}})
            elif ("video/" in content_type or re.search(r"\.(ts|m4s|mp4)$", urlsplit(url).path, re.I)) and len(self.segments) < 12:
                self.segments.append({"url": url, "status": response.status, "type": content_type})
        except (PlaywrightError, ValueError):
            # 页面关闭/导航可能中断响应读取。没有取得证据的请求不会计为成功。
            return

    def _observe_api(self, response, content_type):
        """仅观察公开 GET JSON；未知响应大小不读取正文。"""
        if len(self.api_requests) >= 12 or response.request.method != "GET" or "json" not in content_type:
            return
        parsed = urlsplit(response.url)
        headers = {key.lower(): value for key, value in response.request.all_headers().items()}
        if (parsed.username or parsed.password or any(sensitive_parameter(key) for key, _ in parse_qsl(parsed.query))
                or any(sensitive_parameter(key) for key in headers)):
            return
        item = {"url": observed_url(response.url), "method": "GET", "status": response.status,
                "content_type": content_type}
        self.api_requests.append(item)
        length = response.headers.get("content-length", "")
        if response.status != 200:
            item["sample_unavailable"] = "接口未成功；不读取可能含私密信息的错误正文。"
        elif not length.isdecimal() or not 0 < int(length) <= 32_000 or response.headers.get("content-encoding"):
            item["sample_unavailable"] = "响应大小未知、超过32KB或压缩，未读取正文。"
        else:
            try:
                body = response.text()
                if len(body.encode("utf-8")) <= 32_000:
                    item["sample"] = json_sample(json.loads(body))
                else:
                    item["sample_unavailable"] = "实际响应超过32KB，未保留正文。"
            except (PlaywrightError, ValueError):
                item["sample_unavailable"] = "未取得有效JSON样本。"

    def inspect_requests(self):
        return {"requests": self.api_requests.copy(),
                "scope": "仅含当前任务已发生的无凭据GET JSON请求；样本不证明独立HTTP可复现，保存前仍需实际验证。"}

    def open(self, url):
        self._check_public(url)
        self.requests.clear()
        self.api_requests.clear()
        self.failures.clear()
        self.navigation_warning = None
        try:
            response = self.page.goto(url, wait_until="domcontentloaded")
            if response and response.status >= 400:
                raise RuntimeError(f"网站主文档返回 HTTP {response.status}。")
        except PlaywrightTimeout:
            # 某些站点的外部脚本会拖住 DOMContentLoaded。只在主文档已成功且
            # 确有可读内容时继续观察，并公开这一限制；空白页仍按失败处理。
            document_ok = any(r["url"] == observed_url(self.page.url) and r["status"] == 200 for r in self.requests)
            readable = self.page.evaluate("() => !!document.body && document.body.innerText.length > 50")
            if not document_ok or not readable:
                raise
            self.navigation_warning = "部分外部资源加载超时，当前返回可读 DOM；解析规则仍需实际验证。"
        self.page.wait_for_timeout(1200)
        self._check_public(self.page.url)
        return self.describe()

    def html(self, url):
        self.open(url)
        return self.page.url, self.page.content()

    def describe(self):
        html = self.page.content()
        soup = BeautifulSoup(html, "html.parser")
        scripts = [{"src": urljoin(self.page.url, s.get("src", "")), "text": s.get_text()[:5000]}
                   for s in soup.select("script") if not s.get("src") and re.search(r"player_|m3u8|video", s.get_text(), re.I)]
        for node in soup.select("script, style, svg, noscript, img"):
            node.decompose()
        # 保留 class/id/href/form，模型才能据此生成可复用 CSS，而非只记住当前作品链接。
        return {"url": self.page.url, "title": self.page.title(), "html": str(soup)[:32000],
                "html_truncated": len(str(soup)) > 32000, "player_scripts": scripts[:3],
                "requests": self.requests[-15:], "request_failures": self.failures.copy(),
                "navigation_warning": self.navigation_warning}

    def select(self, selector, limit=30):
        soup = BeautifulSoup(self.page.content(), "html.parser")
        return [{"text": n.get_text(" ", strip=True)[:500], "html": str(n)[:2500]}
                for n in soup.select(selector)[:limit]]

    def submit(self, selector, value):
        field = self.page.locator(selector)
        if field.count() != 1:
            raise ValueError("搜索输入框选择器必须恰好匹配一个元素。")
        self.api_requests.clear()
        field.fill(value)
        field.press("Enter")
        self.page.wait_for_timeout(1800)
        self._check_public(self.page.url)
        return self.describe()

    def resolve(self, url):
        self.manifests.clear()
        self.manifest_segments.clear()
        self.segments.clear()
        self.open(url)
        media = []
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            media = []
            for frame in self.page.frames:
                try:
                    videos = frame.evaluate("""() => [...document.querySelectorAll('video')].map(v => {
                        v.muted = true; if (v.paused) v.play().catch(() => {});
                        return {current_time: v.currentTime, duration: Number.isFinite(v.duration) ? v.duration : null,
                            width: v.videoWidth, height: v.videoHeight, ready_state: v.readyState,
                            error: v.error ? v.error.code : null};
                    })""")
                    media += [{**v, "frame_url": frame.url} for v in videos]
                except PlaywrightError:
                    continue
            if self.manifests and self.segments and any(v["current_time"] > 0 and v["ready_state"] >= 2 for v in media):
                break
            self.page.wait_for_timeout(500)
        leaf = [m for m in self.manifests if not m["master"] and m["segments"]]
        observed = {s["url"] for s in self.segments}
        verified_leaf = [m for m in leaf if observed & self.manifest_segments.get(m["url"], set())]
        player_frames = {m["frame_url"] for m in verified_leaf}
        progressed = any(v["frame_url"] in player_frames and v["current_time"] > 0
                         and v["ready_state"] >= 2 and not v["error"] for v in media)
        # 清单成功、分片成功、解码播放分别报告。MP4 只在 video 真正解码后计为可播放。
        return {"page_url": self.page.url, "manifests": self.manifests.copy(),
                "media_requests": self.segments.copy(), "video": media,
                "manifest_verified": bool(leaf), "segment_verified": bool(verified_leaf),
                "playback_verified": progressed, "verified": bool(verified_leaf),
                "duration_seconds": verified_leaf[-1]["duration_seconds"] if verified_leaf else None,
                "request_failures": self.failures.copy(),
                "note": "仅验证采样请求和播放状态，未检查整集内容完整性。"}
