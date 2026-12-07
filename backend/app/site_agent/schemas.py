from typing import Literal
from urllib.parse import urlsplit, parse_qsl
import re

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator, ValidationInfo
import soupsieve


def sensitive_parameter(name: str) -> bool:
    """私有访问参数不能固化到可导出的公共搜索接口。"""
    key = re.sub(r"[^a-z0-9]", "", name.lower())
    return key in {"key", "apikey", "accesskey", "authkey", "appkey", "token", "accesstoken", "refreshtoken", "jwt", "bearer", "csrf", "xsrf", "auth", "authorization", "sign", "signature", "cookie", "session", "sessionid", "phpsessid", "password", "secret", "credential"} or key.endswith(("token", "secret", "signature", "apikey", "accesskey", "authkey"))


class SearchApiRule(BaseModel):
    """只读公共 GET JSON 搜索；详情地址仍交给已验证的 HTML 详情规则。"""

    model_config = ConfigDict(extra="forbid")
    url: str = Field(max_length=3000, description="无凭据的公开 GET JSON 搜索地址，必须含 {query}，页码可用 {page}")
    items_path: str = Field(default="", max_length=200, description="列表字段点路径；空串表示根数组，例如 data.list")
    title_path: str = Field(min_length=1, max_length=200)
    url_path: str = Field(min_length=1, max_length=200, description="每项详情页面地址的字段路径，不是作品数字ID")

    @field_validator("url")
    @classmethod
    def public_template(cls, value):
        parsed = urlsplit(value)
        if (parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password
                or parsed.fragment or "{query}" not in value or any(sensitive_parameter(key) and not (key.lower() == "key" and parameter == "{query}") for key, parameter in parse_qsl(parsed.query))
                or any(field not in ("query", "page") for field in re.findall(r"\{([^{}]*)\}", value))):
            raise ValueError("搜索接口必须使用无鉴权参数的 HTTP(S) 地址，只能含 {query} 和 {page} 占位符。")
        return value

    @field_validator("items_path", "title_path", "url_path")
    @classmethod
    def field_path(cls, value):
        parts = value.split(".") if value else []
        if any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*|[0-9]+", part)
               or part in ("__proto__", "prototype", "constructor") for part in parts):
            raise ValueError("JSON 字段路径只支持普通字段名和数字下标，以点分隔。")
        return value


class PlaybackRule(BaseModel):
    """按播放器来源复用的规则，不能把某一集的媒体地址固化为规则。"""

    model_config = ConfigDict(extra="forbid")
    mode: Literal["direct", "lucky_aes"]
    parser_url: str = Field(default="", max_length=3000, description="lucky_aes 播放器地址，必须包含 {url} 包装参数占位符")
    key_salt: str = Field(default="lemon", max_length=100, description="从播放器公开脚本确认的派生盐值，不是 AI Key")
    media_referer: Literal["none", "parser", "episode"] = "none"

    @model_validator(mode="after")
    def valid_parser(self):
        if self.mode == "lucky_aes":
            parsed = urlsplit(self.parser_url)
            if (parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username
                    or parsed.password or parsed.fragment or "{url}" not in self.parser_url):
                raise ValueError("播放器必须是公共 HTTP(S) 地址模板，并包含 {url}。")
        elif self.parser_url:
            raise ValueError("direct 模式不需要播放器地址。")
        return self


class SiteSpec(BaseModel):
    """模型提供站点规则，经完整流程验证后写入带函数正文的 Python 脚本。"""

    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=100)
    base_url: str = Field(max_length=2000)
    search_url: str = Field(max_length=3000, description="完整搜索 URL，关键词位置用 {query}，页码用可选 {page}")
    search_api: SearchApiRule | None = Field(default=None, description="独立 HTTP 验证可用的公共 JSON 搜索；不可用时回退已有 HTML 搜索规则")
    search_item: str = Field(max_length=300, description="每个搜索结果的 CSS 选择器")
    search_title: str = Field(max_length=300, description="结果内标题元素 CSS 选择器")
    search_link: str = Field(max_length=300, description="结果内详情链接 CSS 选择器；空字符串表示结果元素本身")
    search_empty: str = Field(default="", max_length=300, description="明确表示搜索无结果的元素选择器，不能是通用容器")
    detail_title: str = Field(max_length=300)
    line_names: str = Field(max_length=300, description="线路名称元素 CSS 选择器，与剧集组按顺序对应")
    episode_groups: str = Field(max_length=300, description="每条线路的剧集容器 CSS 选择器")
    episode_links: str = Field(default="a[href]", max_length=300)
    page_transport: Literal["browser", "http"] = Field(default="browser", description="普通页面的访问方式；http 必须通过实际搜索和详情验证")
    line_url_selector: str | None = Field(default=None, max_length=300, description="集数需要单独线路页面时，线路名称元素内的链接选择器；空串取名称元素自身 href；null 表示详情内嵌全部线路")
    player_variable: str = Field(default="player_aaaa", pattern=r"^[A-Za-z_$][A-Za-z0-9_$]{0,79}$")
    playback_rules: dict[str, PlaybackRule] = Field(default_factory=dict, max_length=30, description="按本集播放器配置的 from 字段匹配；* 为默认规则。只支持 direct 和已确认的 Lucky AES 协议；空对象保留浏览器嗅探。")

    @field_validator("line_url_selector")
    @classmethod
    def valid_line_url_selector(cls, value):
        if value:
            try:
                soupsieve.compile(value)
            except Exception:
                raise ValueError("线路链接 CSS 选择器无效") from None
        return value

    @field_validator("base_url", "search_url")
    @classmethod
    def valid_url(cls, value):
        parsed = urlsplit(value)
        if parsed.scheme not in ("https", "http") or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("必须是没有内嵌账号密码的 HTTP(S) URL")
        if parsed.fragment:
            raise ValueError("URL 不应包含 fragment")
        return value

    @field_validator("search_url")
    @classmethod
    def query_placeholder(cls, value):
        if "{query}" not in value:
            raise ValueError("搜索 URL 必须包含 {query}")
        return value

    @field_validator("search_item", "search_title", "search_link", "detail_title", "line_names", "episode_groups", "episode_links", "search_empty")
    @classmethod
    def valid_selector(cls, value, info: ValidationInfo):
        if not value.strip() and info.field_name not in ("search_title", "search_link", "search_empty"):
            raise ValueError("此 CSS 选择器不能为空")
        if value:
            try:
                soupsieve.compile(value)
            except Exception:
                raise ValueError("CSS 选择器无效") from None
        return value


class LibreTVSpec(BaseModel):
    """已知站点的公开查询协议，由宿主选择，不是模型可提交的 Tool Schema。"""

    model_config = ConfigDict(extra="forbid")
    protocol: Literal["libretv"] = "libretv"
    name: str = "MQTV"
    base_url: Literal["http://tv.maolike.cn", "https://tv.maolike.cn"]
    page_transport: Literal["http"] = "http"


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    site_url: str = Field(min_length=8, max_length=2000)
    keyword: str = Field(default="租借女友", min_length=1, max_length=100)
    operation: Literal["search", "workflow"] = Field(default="search", description="日常查询默认只搜索；workflow 用于明确要求的完整验证")


class AdapterCall(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    operation: Literal["workflow", "search", "detail", "line", "resolve"]
    keyword: str = Field(default="", max_length=100)
    url: str = Field(default="", max_length=3000)
    page: int = Field(default=1, ge=1, le=100)

    result_index: int = Field(default=0, ge=0, le=99, description="workflow 进入的搜索结果序号，从 0 开始")
    line_id: str = Field(default="", max_length=100, description="detail 可指定线路，line 必须指定线路")

    @field_validator("keyword")
    @classmethod
    def trim_keyword(cls, value):
        return value.strip()

    @model_validator(mode="after")
    def required_input(self):
        if self.operation in ("search", "workflow") and not self.keyword:
            raise ValueError("搜索和完整流程需要 keyword。")
        if self.operation in ("detail", "line", "resolve") and not self.url:
            raise ValueError("详情和播放解析需要 url。")
        if self.operation == "line" and not self.line_id:
            raise ValueError("读取线路需要 line_id。")
        return self
