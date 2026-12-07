"""媒体证据检查：只读取 HLS 文本，不下载分片，不把解析成功等同于播放成功。"""

from urllib.parse import urljoin, urlsplit

from .browser import playlist_info, public_url
from .transport import HttpSession, PageFetchError


def check_media_url(url):
    """拒绝包装参数、播放器页面、blob 和不受支持的媒体类型。"""
    try:
        public_url(url)
    except ValueError as error:
        if str(error) == "网站域名无法解析。":
            raise PageFetchError("媒体域名暂时无法解析，请检查网络后重试。") from None
        # URL 格式/域名错误属于解析边界；调用方决定是否需要修订规则。
        raise ValueError("解析结果不是可访问的公共 HTTP(S) 媒体地址。") from None
    path = urlsplit(url).path.lower()
    if not path.endswith((".m3u8", ".mp4", ".flv", ".mpd")):
        raise ValueError("解析结果不是支持的媒体地址，不能返回播放器页面或加密令牌。")
    return "hls" if path.endswith(".m3u8") else path.rsplit(".", 1)[-1]


def inspect_manifest(url, headers):
    """检查入口及至多一个子清单；网络故障保留已解析地址，不触发 AI 重写。"""
    result = {"manifests": [], "manifest_verified": False, "segment_verified": False,
              "playback_verified": False, "verified": False, "duration_seconds": None,
              "verification_error": None}
    if not urlsplit(url).path.lower().endswith(".m3u8"):
        return result
    try:
        with HttpSession("", headers=headers) as session:
            current = url
            for depth in range(2):
                actual, body = session.html(current)
                info = playlist_info(body)
                if not info:
                    raise PageFetchError("媒体服务器没有返回有效 HLS 清单。")
                result["manifests"].append({"url": actual, "headers": headers, **info})
                if not info["master"]:
                    result.update(manifest_verified=bool(info["segments"]), duration_seconds=info["duration_seconds"])
                    break
                children = [line.strip() for line in body.splitlines() if line.strip() and not line.startswith("#")]
                if depth == 0 and children:
                    current = urljoin(actual, children[0])
                else:
                    raise PageFetchError("主清单没有可验证的子媒体清单。")
    except (PageFetchError, ValueError) as error:
        result["verification_error"] = str(error)
    return result
