"""已验证的访问方式：普通 HTTP 获取 HTML，只有配置需要时才启动浏览器。"""

from contextlib import contextmanager
from urllib.parse import urljoin

import httpx

from .browser import BrowserSession, public_url


class PageFetchError(RuntimeError):
    """传输失败不是解析规则失效，不应交给 AI 重写脚本。"""


class HttpSession:
    def __init__(self, base_url, *, transport=None, headers=None):
        self.client = httpx.Client(
            timeout=httpx.Timeout(25, connect=10), follow_redirects=False, transport=transport,
            headers={"User-Agent": "Mozilla/5.0", **({"Referer": base_url} if base_url else {}), **(headers or {})},
        )

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.client.close()

    def html(self, url):
        return self._text(url)

    def json_api(self, url, *, payload=None):
        """读取固定站点的 JSON 查询响应，禁止重定向和继承 Cookie。"""
        self.client.cookies.clear()
        return self._text(url, payload=payload, follow_redirects=False)[1]

    def _text(self, url, *, payload=None, follow_redirects=True):
        # 手动处理重定向，每个目标都先验证，不能被公网网站引向本机或内网。
        for _ in range(6):
            public_url(url)
            try:
                # 页面和 HLS 都是文本；限制读取量，不能意外下载整集或无限响应。
                method = "GET" if payload is None else "POST"
                with self.client.stream(method, url, json=payload) as response:
                    chunks, size = [], 0
                    if response.is_success:
                        for chunk in response.iter_bytes():
                            size += len(chunk)
                            if size > 4_000_000:
                                raise PageFetchError("网站文本响应超过 4 MB 限制。")
                            chunks.append(chunk)
                    body = b"".join(chunks).decode(response.encoding or "utf-8", errors="replace")
            except httpx.HTTPError:
                raise PageFetchError("网站 HTTP 请求失败或超时，请检查网络后重试。") from None
            if response.is_redirect:
                if not follow_redirects:
                    raise PageFetchError("站点查询接口发生重定向。")
                if not response.headers.get("location"):
                    raise PageFetchError("网站重定向未提供目标地址。")
                url = urljoin(str(response.url), response.headers["location"])
                continue
            if not response.is_success:
                raise PageFetchError(f"网站 HTTP 请求返回 {response.status_code}。")
            return str(response.url), body
        raise PageFetchError("网站重定向次数超过限制。")


@contextmanager
def page_session(spec, browser=None, *, media=False):
    """共享调用方会话；播放嗅探才需要具备 resolve 的浏览器。"""
    if browser is not None and (not media or hasattr(browser, "resolve")):
        yield browser
        return
    if media or spec.get("page_transport", "browser") == "browser":
        with BrowserSession() as session:
            yield session
    else:
        with HttpSession(spec["base_url"]) as session:
            yield session
