"""MQTV 公开查询协议。源配置从站点读取，访问地址和操作由宿主限定。"""

import json
import re
from urllib.parse import parse_qs, urlencode, urlsplit

from ..network.browser import public_url
from ..errors import AdapterRuleError
from ..network.playback import check_media_url, inspect_manifest
from ..schemas import LibreTVSpec, sensitive_parameter
from ..network.transport import HttpSession, PageFetchError

MAX_SOURCES = 40


def libretv_spec(site_url):
    """只对已核实部署启用专用协议。"""
    parsed = urlsplit(site_url)
    if (parsed.hostname or "").rstrip(".").lower() != "tv.maolike.cn":
        return None
    if parsed.port not in (None, 443 if parsed.scheme == "https" else 80):
        return None
    return LibreTVSpec(base_url=f"{parsed.scheme}://tv.maolike.cn")


class LibreTV:
    def __init__(self, spec):
        self.base = LibreTVSpec.model_validate(spec).base_url

    def _query(self, path, payload=None):
        """接口响应只作为数据处理，不写入凭据或请求正文。"""
        try:
            with HttpSession(self.base) as session:
                body = session.json_api(self.base + path, payload=payload)
        except PageFetchError as error:
            raise PageFetchError(f"MQTV {path.partition('?')[0]}：{error}") from None
        try:
            data = json.loads(body)
        except (ValueError, RecursionError):
            raise AdapterRuleError("MQTV 查询接口没有返回有效 JSON。") from None
        if not isinstance(data, dict):
            raise AdapterRuleError("MQTV 查询接口响应结构已变化。")
        return data

    def sources(self):
        status = self._query("/api/status")
        if status.get("passwordRequired") is not False:
            raise PageFetchError("MQTV 当前需要授权，无法使用公开查询。")
        rows = status.get("defaultSources")
        if not isinstance(rows, list):
            raise AdapterRuleError("MQTV 未返回可识别的公开点播源列表。")
        sources = {}
        for row in rows[:MAX_SOURCES]:
            if not isinstance(row, dict) or row.get("isAdult"):
                continue
            key, name = row.get("key"), row.get("name")
            if not isinstance(key, str) or not key or len(key) > 100 or not isinstance(name, str):
                continue
            source = {"key": key, "name": name}
            try:
                for field in ("url", "detail"):
                    value = row.get(field)
                    if field == "detail" and not value:
                        continue
                    if not isinstance(value, str) or any(sensitive_parameter(p) for p in parse_qs(urlsplit(value).query, keep_blank_values=True)):
                        raise ValueError("公开源地址无效")
                    source[field] = public_url(value)
            except ValueError:
                continue
            if row.get("type") in ("t4", "drpy"):
                source["type"] = row["type"]
            sources[key] = source
        if not sources:
            raise PageFetchError("MQTV 当前没有可用的公开点播源。")
        return sources

    def _watch(self, key, video_id, index=None):
        params = {"source": key, "id": video_id}
        if index is not None:
            params["index"] = index
        return self.base + "/watch?" + urlencode(params)

    def search(self, keyword, page=1):
        if not keyword.strip() or len(keyword) > 100 or page != 1:
            raise ValueError("MQTV 搜索需提供 1–100 个字符，接口返回聚合列表。")
        sources = self.sources()
        data = self._query("/api/search", {"wd": keyword.strip(), "sources": list(sources.values()), "filterAdult": True})
        rows = data.get("list")
        if not isinstance(rows, list):
            raise AdapterRuleError("MQTV 搜索结果结构已变化。")
        failures = data.get("failures", [])
        if not rows and isinstance(failures, list) and len(failures) >= len(sources):
            raise PageFetchError("MQTV 的公开点播源暂时全部搜索失败。")
        items, seen = [], set()
        for row in rows:
            if not isinstance(row, dict):
                continue
            key, video_id, title = row.get("sourceKey"), row.get("vodId"), row.get("name")
            if not isinstance(key, str) or key not in sources or not isinstance(video_id, str) or not re.fullmatch(r"[\w-]{1,1000}", video_id, re.ASCII):
                continue
            if not isinstance(title, str) or not title.strip():
                continue
            url = self._watch(key, video_id)
            if url not in seen:
                seen.add(url)
                items.append({"title": title.strip(), "url": url})
            if len(items) == 100:
                break
        if rows and not items:
            raise AdapterRuleError("MQTV 的作品标识或来源字段无法识别。")
        url = self.base + "/api/search"
        return {"request": {"method": "POST", "url": url}, "source_url": url, "page": page,
                "items": items, "empty": not items, "transport": "json_api"}

    def _read_detail(self, url):
        parsed = urlsplit(url)
        base = urlsplit(self.base)
        if (parsed.scheme, parsed.netloc, parsed.path) != (base.scheme, base.netloc, "/watch"):
            raise ValueError("请选择当前 MQTV 站点的作品或集数地址。")
        params = parse_qs(parsed.query)
        key = params.get("source", [""])[0]
        video_id = params.get("id", [""])[0]
        if not re.fullmatch(r"[\w-]{1,1000}", video_id, re.ASCII):
            raise ValueError("MQTV 作品标识无效。")
        sources = self.sources()
        if key not in sources:
            raise PageFetchError("这个作品的点播源当前不可用，请重新搜索。")
        source = sources[key]
        data = self._query("/api/detail?" + urlencode({"id": video_id, "source": json.dumps(source, ensure_ascii=False)}))
        info, episodes = data.get("videoInfo"), data.get("episodes")
        if not isinstance(info, dict) or not isinstance(episodes, list):
            raise AdapterRuleError("MQTV 详情或剧集列表结构已变化。")
        return source, video_id, info, episodes, params.get("index", [""])[0]

    def detail(self, url, line_id=""):
        if line_id and line_id != "1":
            raise ValueError("请选择作品对应的点播线路。")
        source, video_id, info, values, _ = self._read_detail(url)
        episodes = [{"id": f"1:{index + 1}", "name": f"第{index + 1}集",
                     "url": self._watch(source["key"], video_id, index), "url_type": "episode_page"}
                    for index, value in enumerate(values) if isinstance(value, str) and value.strip()]
        if not episodes:
            raise PageFetchError("该来源暂时没有可用剧集。")
        return {"title": info.get("title") or video_id, "url": self._watch(source["key"], video_id),
                "selected_line_id": "1", "episodes_scope": "all",
                "lines": [{"id": "1", "name": source["name"], "episodes_loaded": True, "episodes": episodes}]}

    def resolve(self, url):
        source, _, _, episodes, index = self._read_detail(url)
        if not index.isascii() or not index.isdecimal() or len(index) > 8 or int(index) >= len(episodes):
            raise ValueError("MQTV 集数标识无效。")
        media = episodes[int(index)]
        if not isinstance(media, str) or not media.strip():
            raise PageFetchError("该集暂时没有可用播放地址。")
        if source.get("type") in ("t4", "drpy"):
            media = self._query("/api/play", {"source": source, "episode": media}).get("url")
        if not isinstance(media, str):
            raise PageFetchError("MQTV 当前无法返回媒体地址。")
        try:
            media_type = check_media_url(media)
        except ValueError:
            raise PageFetchError("该集没有返回受支持的公共媒体地址。") from None
        headers = {"User-Agent": "Mozilla/5.0"}
        return {"page_url": url, "source": source["key"], "strategy": "libretv_api", "rule_reused": True,
                "resolved": True, "media_url": media, "media_type": media_type, "headers": headers,
                **inspect_manifest(media, headers), "note": "站点返回了媒体地址。仅检查 HLS 清单。"}
