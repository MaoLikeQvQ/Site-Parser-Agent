import json

from fastapi.responses import HTMLResponse
from scalar_fastapi import AgentScalarConfig, get_scalar_api_reference


SCALAR_JS_URL = (
    "https://cdn.jsdelivr.net/npm/@scalar/api-reference@1.66.1"
)

SCALAR_UI_TRANSLATIONS = {
    "(Collapsed)": "（已折叠）",
    "All": "全部",
    "All Headers": "全部请求头",
    "All Variables": "全部变量",
    "Auth Type": "认证类型",
    "Authentication": "身份认证",
    "Body": "请求体",
    "Clear": "清除",
    "Close Client": "关闭客户端",
    "Close Group": "收起分组",
    "Code Snippet": "代码片段",
    "Command": "Command 键",
    "Cookies": "Cookie",
    "Copy URL": "复制 URL",
    "Enabled": "启用",
    "Enter": "Enter 键",
    "Esc": "Esc 键",
    "Form": "表单",
    "Headers": "请求头",
    "HTTP Method:": "HTTP 方法：",
    "Integer numbers.": "整数。",
    "Key": "键",
    "Open Group": "展开分组",
    "Powered By Scalar.com": "由 Scalar.com 提供支持",
    "Press": "按",
    "Query": "查询",
    "Query Parameters": "查询参数",
    "Raw": "原始",
    "Request Body": "请求体",
    "Request Example for": "请求示例：",
    "Required": "必填",
    "Response": "响应",
    "Search": "搜索",
    "Select": "选择",
    "Send": "发送",
    "Send Request": "发送请求",
    "Show sidebar": "显示侧边栏",
    "Successful Response": "请求成功",
    "Tab": "Tab 键",
    "Validation Error": "请求参数校验失败",
    "Value": "值",
    "Variables": "变量",
    "then": "然后",
    "to exit": "退出",
}

SCALAR_ATTRIBUTE_TRANSLATIONS = {
    "API Client": "API 客户端",
    "Clear Value": "清除值",
    "More Information": "更多信息",
    "Notifications alt+T": "通知 alt+T",
    "Response": "响应",
    "Set dark mode": "切换深色模式",
    "Set light mode": "切换浅色模式",
    "Show sidebar": "显示侧边栏",
    "undefined Key": "参数键",
    "undefined Value": "参数值",
}


def get_api_reference(openapi_url: str) -> HTMLResponse:
    response = get_scalar_api_reference(
        openapi_url=openapi_url,
        title="Agent Learning API 文档",
        scalar_js_url=SCALAR_JS_URL,
        dark_mode=False,
        default_open_all_tags=False,
        hide_client_button=True,
        order_schema_properties_by="preserve",
        persist_auth=False,
        show_developer_tools="never",
        telemetry=False,
        agent=AgentScalarConfig(disabled=True),
        overrides={
            "localization": {"locale": "zh-CN"},
            "mcp": {"disabled": True},
        },
    )
    html = response.body.decode("utf-8").replace(
        "</body>", f"{_localization_script()}</body>"
    )
    return HTMLResponse(html)


def _localization_script() -> str:
    text_translations = json.dumps(
        SCALAR_UI_TRANSLATIONS, ensure_ascii=False, separators=(",", ":")
    )
    attribute_translations = json.dumps(
        SCALAR_ATTRIBUTE_TRANSLATIONS, ensure_ascii=False, separators=(",", ":")
    )
    return f"""
<script>
(() => {{
  const textTranslations = {text_translations};
  const attributeTranslations = {attribute_translations};
  const translatedAttributes = ["aria-label", "placeholder", "title"];
  const technicalSelector =
    'code, pre, script, style, textarea, [contenteditable="true"]';

  const translateAttribute = (value) => {{
    if (attributeTranslations[value]) return attributeTranslations[value];
    if (value.startsWith("Request: ")) return `请求：${{value.slice(9)}}`;
    if (value.startsWith("Include ") && value.endsWith(" in request")) {{
      return `在请求中包含 ${{value.slice(8, -11)}}`;
    }}
    if (value.startsWith("Request Example for ")) {{
      return `请求示例：${{value.slice(20)}}`;
    }}
    return value;
  }};

  const translateElement = (element) => {{
    for (const attribute of translatedAttributes) {{
      const value = element.getAttribute(attribute);
      if (!value) continue;
      const translated = translateAttribute(value);
      if (translated !== value) element.setAttribute(attribute, translated);
    }}
  }};

  const translateTextNode = (node) => {{
    if (node.parentElement?.closest(technicalSelector)) return;
    const original = node.nodeValue ?? "";
    const value = original.trim();
    let translated = textTranslations[value];
    const sendRequestMatch = value.match(/^Send ([a-z]+) request to (.+)$/i);
    if (!translated && sendRequestMatch) {{
      translated = `发送 ${{sendRequestMatch[1].toUpperCase()}} 请求至 ${{sendRequestMatch[2]}}`;
    }}
    if (!translated) return;
    node.nodeValue = original.replace(value, translated);
  }};

  const translateTree = (root) => {{
    translateElement(root);
    root.querySelectorAll("*").forEach(translateElement);
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    let node = walker.nextNode();
    while (node) {{
      translateTextNode(node);
      node = walker.nextNode();
    }}
  }};

  let scheduled = false;
  const translateScalar = () => {{
    scheduled = false;
    document.querySelectorAll(".scalar").forEach(translateTree);
  }};
  const scheduleTranslation = () => {{
    if (scheduled) return;
    scheduled = true;
    requestAnimationFrame(translateScalar);
  }};

  new MutationObserver(scheduleTranslation).observe(document.body, {{
    attributes: true,
    attributeFilter: translatedAttributes,
    characterData: true,
    childList: true,
    subtree: true,
  }});
  scheduleTranslation();
}})();
</script>
"""
