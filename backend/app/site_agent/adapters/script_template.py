"""站点脚本模板：保存时嵌入已验证规则，函数正文一起复制到站点目录。

本文件和导出的 adapter.py 执行同一套函数。普通调用不依赖模型或 AI 配置。
"""

import base64
import hashlib
import json
import re
from urllib.parse import quote, unquote, urljoin, urlsplit

from bs4 import BeautifulSoup

from app.site_agent.network.transport import page_session, PageFetchError
from app.site_agent.errors import AdapterRuleError
from app.site_agent.network.playback import check_media_url, inspect_manifest
from app.site_agent.sources.libretv import LibreTV


SPEC = None  # 保存时替换为此站点的规则，不包含 API Key。


class SearchApiUnavailable(ValueError):
    """API 无法提供约定结构时尝试已验证的 HTML 规则。"""


def json_path(value, path):
    """只遍历自有 JSON 字段和数组下标，不执行表达式。"""
    for part in path.split(".") if path else []:
        if isinstance(value, dict) and part in value:
            value = value[part]
        elif isinstance(value, list) and part.isdecimal() and int(part) < len(value):
            value = value[int(part)]
        else:
            raise SearchApiUnavailable("接口字段不匹配，已尝试网页搜索。")
    return value


class SiteScript:
    def __init__(self, spec, browser=None):
        self.spec = spec
        self.browser = browser
        self.libretv = LibreTV(spec) if spec.get("protocol") == "libretv" else None

    def scoped(self, url):
        resolved = urljoin(self.spec["base_url"], url)
        if urlsplit(resolved).netloc != urlsplit(self.spec["base_url"]).netloc:
            raise ValueError("详情和剧集地址必须属于该适配器站点。")
        return resolved

    def build_search_request(self, keyword, page=1):
        """构造搜索请求 JSON；每次使用当前关键词，不能固化作品地址。"""
        if not keyword.strip():
            raise ValueError("请输入搜索关键词。")
        if not 1 <= page <= 100:
            raise ValueError("页码必须在 1–100 之间。")
        return {"method": "GET", "url": self.spec["search_url"].replace("{query}", quote(keyword, safe="")).replace("{page}", str(page))}

    def parse_search_results(self, html, source_url, page=1):
        """只解析结果列表，便于独立调试和复用，不在此处发起网络请求。"""
        soup = BeautifulSoup(html, "html.parser")
        items, seen = [], set()
        nodes = soup.select(self.spec["search_item"])
        if not nodes:
            # 只有明确匹配站点的“无结果”标记才属于正常空搜索。
            # 空白页、验证码或选择器失效不能被伪装成正常的空列表。
            empty_selector = self.spec.get("search_empty")
            if not empty_selector or not soup.select_one(empty_selector):
                raise AdapterRuleError("搜索规则没有提取到结果，且未匹配无结果标记，请检查选择器或站点页面。")
        for node in nodes[:100]:
            title = node.select_one(self.spec["search_title"]) if self.spec["search_title"] else node
            link = node.select_one(self.spec["search_link"]) if self.spec["search_link"] else node
            if title is None or link is None or not link.get("href"):
                raise AdapterRuleError("搜索结果结构发生变化：标题或详情链接缺失。")
            try:
                href = self.scoped(urljoin(source_url, link["href"]))
            except ValueError:
                raise AdapterRuleError("搜索结果链接超出当前站点，可能发生了域名迁移。") from None
            text = title.get_text(" ", strip=True)
            if not text:
                raise AdapterRuleError("搜索结果标题为空，请检查标题选择器。")
            if href not in seen:
                items.append({"title": text, "url": href})
                seen.add(href)
        return {"items": items, "page": page, "source_url": source_url, "empty": not items}

    def search(self, keyword, page=1):
        """优先无凭据 JSON API；不可用时回退已保存的 HTML 规则。"""
        if self.libretv:
            return self.libretv.search(keyword, page)
        request = self.build_search_request(keyword, page)
        api_rule = self.spec.get("search_api")
        fallback = None
        if api_rule:
            try:
                return self.search_api(keyword, page, api_rule)
            except (SearchApiUnavailable, PageFetchError):
                # 不把网络或鉴权错误冒充空结果，也不把异常正文写入结果。
                fallback = "公开搜索接口不可用，已回退网页解析。"
        with page_session(self.spec, self.browser) as browser:
            actual_url, html = browser.html(request["url"])
        result = {"request": request, **self.parse_search_results(html, actual_url, page)}
        if fallback:
            result.update(transport="html", api_fallback=fallback)
        return result

    def search_api(self, keyword, page, rule):
        """API 请求独立于浏览器 Cookie；传输复用逐跳公共地址与大小限制。"""
        url = rule["url"].replace("{query}", quote(keyword, safe="")).replace("{page}", str(page))
        with page_session({"base_url": self.spec["base_url"], "page_transport": "http"}) as session:
            actual, body = session.html(url)
        try:
            rows = json_path(json.loads(body), rule.get("items_path", ""))
        except json.JSONDecodeError:
            raise SearchApiUnavailable("接口未返回 JSON，已尝试网页搜索。") from None
        if not isinstance(rows, list):
            raise SearchApiUnavailable("接口结果不是列表，已尝试网页搜索。")
        items, seen = [], set()
        for row in rows[:100]:
            title = json_path(row, rule["title_path"])
            target = json_path(row, rule["url_path"])
            if not isinstance(title, str) or not title.strip() or not isinstance(target, str) or not target.strip():
                raise SearchApiUnavailable("接口作品标题或详情地址缺失，已尝试网页搜索。")
            try:
                href = self.scoped(urljoin(self.spec["base_url"], target))
                parsed = urlsplit(href)
                if parsed.scheme not in ("http", "https") or parsed.username or parsed.password:
                    raise ValueError()
            except ValueError:
                raise SearchApiUnavailable("接口详情地址超出站点，已尝试网页搜索。") from None
            if href not in seen:
                items.append({"title": title.strip(), "url": href})
                seen.add(href)
        return {"request": {"method": "GET", "url": url}, "items": items, "page": page,
                "source_url": actual, "empty": not items, "transport": "json_api"}

    def parse_episodes(self, group_html, source_url, line_id):
        """一条线路只从自己的容器提取集数，防止不同线路串集。"""
        group = BeautifulSoup(group_html, "html.parser")
        episodes = []
        for link in group.select(self.spec["episode_links"]):
            name = link.get_text(" ", strip=True)
            if not link.get("href") or not name:
                raise AdapterRuleError(f"线路 {line_id} 的集数名称或地址缺失。")
            try:
                url = self.scoped(urljoin(source_url, link["href"]))
            except ValueError:
                raise AdapterRuleError(f"线路 {line_id} 的集数地址超出站点范围。") from None
            episodes.append({"id": f"{line_id}:{len(episodes) + 1}", "name": name, "url": url, "url_type": "episode_page"})
        if not episodes:
            raise AdapterRuleError(f"线路 {line_id} 没有解析出剧集。")
        return episodes

    def parse_lines(self, html, source_url):
        """本页已有的集数直接返回；只含线路链接时标记未加载，不预取其他线路。"""
        soup = BeautifulSoup(html, "html.parser")
        names = soup.select(self.spec["line_names"])
        groups = soup.select(self.spec["episode_groups"])
        linked = self.spec.get("line_url_selector") is not None
        if not names or (groups and len(names) != len(groups)) or (not linked and len(names) != len(groups)):
            raise AdapterRuleError("详情规则失效：线路名称与剧集组数量不一致。")
        lines = []
        for index, name in enumerate(names):
            text = name.get_text(" ", strip=True)
            if not text:
                raise AdapterRuleError("线路名称为空。")
            line_id = str(index + 1)
            group = groups[index] if groups else None
            if group is not None and group.select(self.spec["episode_links"]):
                lines.append({"id": line_id, "name": text, "episodes_loaded": True,
                              "episodes": self.parse_episodes(str(group), source_url, line_id)})
                continue
            if not linked:
                raise AdapterRuleError(f"线路 {line_id} 没有解析出剧集。")
            selector = self.spec["line_url_selector"]
            link = name.select_one(selector) if selector else name
            if link is None or not link.get("href"):
                raise AdapterRuleError(f"线路 {line_id} 缺少获取集数的页面地址。")
            try:
                line_url = self.scoped(urljoin(source_url, link["href"]))
            except ValueError:
                raise AdapterRuleError("线路页面地址超出站点范围。") from None
            lines.append({"id": line_id, "name": text, "source_url": line_url,
                          "episodes_loaded": False, "episodes": []})
        return {"lines": lines}

    def parse_detail(self, html, source_url):
        """纯 HTML 解析不会发起额外线路请求。"""
        title = BeautifulSoup(html, "html.parser").select_one(self.spec["detail_title"])
        if not title or not title.get_text(strip=True):
            raise AdapterRuleError("详情规则失效：标题缺失。")
        return {"title": title.get_text(" ", strip=True), "url": source_url, **self.parse_lines(html, source_url)}

    def detail(self, url, line_id=""):
        """进入详情只补取选中线路；详情本来含全部线路时一次返回全部。"""
        if self.libretv:
            return self.libretv.detail(url, line_id)
        with page_session(self.spec, self.browser) as browser:
            actual_url, html = browser.html(self.scoped(url))
            result = self.parse_detail(html, actual_url)
            selected_id = line_id or result["lines"][0]["id"]
            selected = next((line for line in result["lines"] if line["id"] == selected_id), None)
            if selected is None:
                raise ValueError("所选线路不存在。")
            if not selected["episodes_loaded"]:
                line_url, line_html = browser.html(selected["source_url"])
                groups = BeautifulSoup(line_html, "html.parser").select(self.spec["episode_groups"])
                if len(groups) != 1:
                    raise AdapterRuleError("独立线路页必须匹配唯一剧集容器。")
                selected.update(episodes=self.parse_episodes(str(groups[0]), line_url, selected_id), episodes_loaded=True)
            result["selected_line_id"] = selected_id
            result["episodes_scope"] = "all" if all(line["episodes_loaded"] for line in result["lines"]) else "selected"
            return result

    def line(self, url, line_id):
        """切换到尚未加载的线路时调用，只获取该线路，不获取其他线路或播放页。"""
        result = self.detail(url, line_id)
        return {"detail_url": result["url"], "line": next(line for line in result["lines"] if line["id"] == line_id)}

    def parse_player_config(self, html):
        """只读本集的 JSON 配置，不执行网页 JS；同线路各集共享这一函数。"""
        variable = re.escape(self.spec.get("player_variable", "player_aaaa"))
        match = re.search(r"(?:var|let|const)\s+" + variable + r"\s*=\s*", html)
        try:
            if not match:
                raise ValueError()
            config, _ = json.JSONDecoder().raw_decode(html[match.end():])
            if not isinstance(config, dict) or not isinstance(config.get("url"), str) or not config["url"]:
                raise ValueError()
            token = config["url"]
            encryption = int(config.get("encrypt", 0))
            # MacCMS 的 encrypt 只处理包装参数编码，不能把 MCZY 包装值当媒体 URL。
            if encryption == 2:
                token = base64.b64decode(token, validate=True).decode("utf-8")
            if encryption in (1, 2):
                token = re.sub(r"%u([0-9a-fA-F]{4})", lambda m: chr(int(m[1], 16)), token)
                token = unquote(token, encoding="latin-1")
            elif encryption != 0:
                raise ValueError()
            return {"source": str(config.get("from", "")), "token": token,
                    "resource_id": str(config.get("id", "")), "source_id": str(config.get("sid", "")),
                    "episode_number": str(config.get("nid", ""))}
        except (ValueError, TypeError, UnicodeError):
            raise AdapterRuleError("本集播放器 JSON 参数缺失或编码结构改变。") from None

    def build_playback_request(self, player):
        """按 from 选择规则；只替换本集参数，不固化作品、集数或媒体地址。"""
        rules = self.spec.get("playback_rules", {})
        rule = rules.get(player["source"]) or rules.get("*")
        if not rule:
            raise AdapterRuleError(f"播放器来源 {player['source']} 尚无可复用播放规则。")
        return {"mode": rule["mode"], "url": rule["parser_url"].replace("{url}", quote(player["token"], safe=""))
                if rule["mode"] == "lucky_aes" else player["token"], "rule": rule}

    def parse_playback_response(self, html, rule):
        """Lucky 播放器：按页面动态元数据派生 AES key/IV，跨集复用同一算法。"""
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        from cryptography.hazmat.primitives.padding import PKCS7

        try:
            soup = BeautifulSoup(html, "html.parser")
            values = soup.select_one('meta[name="viewport"]')["id"].removeprefix("now_")
            order = soup.select_one('meta[charset="UTF-8"]')["id"].removeprefix("now_")
            if len(values) != len(order) or not order.isdecimal() or len(set(order)) != len(order):
                raise ValueError()
            seed = "".join(value for _, value in sorted(zip(order, values), key=lambda pair: int(pair[0])))
            digest = hashlib.md5((seed + rule.get("key_salt", "lemon")).encode()).hexdigest()
            # config 的其他属性含 JS 单引号；只读取其中严格 JSON 编码的 url 字符串。
            match = re.search(r'\bvar\s+config\s*=\s*\{\s*"theme"\s*:\s*"[^"\r\n]*"\s*,\s*"url"\s*:\s*("(?:[^"\\]|\\.)*")', html)
            if not match:
                raise ValueError()
            ciphertext = base64.b64decode(json.loads(match[1]), validate=True)
            decryptor = Cipher(algorithms.AES(digest[16:].encode()), modes.CBC(digest[:16].encode())).decryptor()
            padded = decryptor.update(ciphertext) + decryptor.finalize()
            unpadder = PKCS7(128).unpadder()
            return (unpadder.update(padded) + unpadder.finalize()).decode("utf-8")
        except (ValueError, TypeError, KeyError, UnicodeError):
            raise AdapterRuleError("播放器页面结构或 AES 解码规则已改变，需要修订播放规则。") from None

    def resolve(self, url):
        if self.libretv:
            return self.libretv.resolve(url)
        """按需解析一集；已保存播放规则时走固定 HTTP/解码函数，不调用 AI。"""
        url = self.scoped(url)
        if not self.spec.get("playback_rules"):
            with page_session(self.spec, self.browser, media=True) as browser:
                result = browser.resolve(url)
            primary = next((m for m in reversed(result.get("manifests", [])) if not m.get("master")), None)
            return {**result, "resolved": bool(primary), "media_url": primary["url"] if primary else None,
                    "media_type": "hls" if primary else None, "headers": primary.get("headers", {}) if primary else {},
                    "strategy": "browser_sniff", "rule_reused": False}
        with page_session(self.spec, self.browser) as pages:
            actual, html = pages.html(url)
            player = self.parse_player_config(html)
            request = self.build_playback_request(player)
            parser_url = None
            media_url = request["url"]
            if request["mode"] == "lucky_aes":
                parser_url, parser_html = pages.html(request["url"])
                media_url = self.parse_playback_response(parser_html, request["rule"])
        try:
            media_type = check_media_url(media_url)
        except ValueError as error:
            raise AdapterRuleError(str(error)) from None
        headers = {"User-Agent": "Mozilla/5.0"}
        policy = request["rule"].get("media_referer", "none")
        if policy != "none":
            headers["Referer"] = parser_url if policy == "parser" and parser_url else actual
        return {"page_url": actual, "source": player["source"], "resource_id": player["resource_id"],
                "source_id": player["source_id"], "episode_number": player["episode_number"],
                "strategy": request["mode"], "rule_reused": True, "parser_url": parser_url,
                "resolved": True, "media_url": media_url, "media_type": media_type, "headers": headers,
                **inspect_manifest(media_url, headers),
                "note": "已按保存规则解析本集地址；仅检查清单，不下载分片或验证视频解码、整集完整性。"}

    def workflow(self, keyword, page=1, result_index=0, on_step=None):
        """固定执行完整流程，默认进入首条结果；所有中间结果均为 JSON 对象。"""
        def emit(stage, result):
            if on_step:
                on_step({"stage": stage, "result": result})

        with page_session(self.spec, self.browser) as browser:
            script = SiteScript(self.spec, browser)
            search_result = script.search(keyword, page)
            emit("search", search_result)
            items = search_result["items"]
            selected, detail_result = None, None
            if items:
                if not 0 <= result_index < len(items):
                    raise ValueError("所选搜索结果序号超出范围。")
                selected = items[result_index]
                detail_result = script.detail(selected["url"])
                emit("detail", detail_result)
                emit("lines", {"lines": detail_result["lines"]})
        return {"schema_version": 2, "site_url": self.spec["base_url"], "keyword": keyword,
                "search": search_result, "selected_result": selected, "detail": detail_result,
                "address_type": "episode_page"}


# 导出的模块函数可由其他 Python 程序直接 import；也可用下面的 CLI。
def build_search_request(keyword, page=1):
    return SiteScript(SPEC).build_search_request(keyword, page)


def parse_search_results(html, source_url, page=1):
    return SiteScript(SPEC).parse_search_results(html, source_url, page)


def search(keyword, page=1, *, browser=None):
    return SiteScript(SPEC, browser).search(keyword, page)


def parse_episodes(group_html, source_url, line_id):
    return SiteScript(SPEC).parse_episodes(group_html, source_url, line_id)


def parse_lines(html, source_url):
    return SiteScript(SPEC).parse_lines(html, source_url)


def parse_detail(html, source_url):
    return SiteScript(SPEC).parse_detail(html, source_url)


def detail(url, line_id="", *, browser=None):
    return SiteScript(SPEC, browser).detail(url, line_id)


def line(url, line_id, *, browser=None):
    return SiteScript(SPEC, browser).line(url, line_id)


def resolve(url, *, browser=None):
    return SiteScript(SPEC, browser).resolve(url)


def parse_player_config(html):
    return SiteScript(SPEC).parse_player_config(html)


def build_playback_request(player):
    return SiteScript(SPEC).build_playback_request(player)


def parse_playback_response(html, rule):
    return SiteScript(SPEC).parse_playback_response(html, rule)


def workflow(keyword, page=1, result_index=0, *, browser=None, on_step=None):
    return SiteScript(SPEC, browser).workflow(keyword, page, result_index, on_step)


def execute(operation, *, keyword="", url="", page=1, result_index=0, line_id="", browser=None, on_step=None):
    if operation == "workflow":
        return workflow(keyword, page, result_index, browser=browser, on_step=on_step)
    if operation == "search":
        result = search(keyword, page, browser=browser)
    elif operation == "detail":
        result = detail(url, line_id, browser=browser)
    elif operation == "line":
        result = line(url, line_id, browser=browser)
    elif operation == "resolve":
        result = resolve(url, browser=browser)
    else:
        raise ValueError("未知适配器操作。")
    if on_step:
        on_step({"stage": operation, "result": result})
    return result


if __name__ == "__main__":
    from app.site_agent.cli import script_main
    script_main(execute)
