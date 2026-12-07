"""将站点规则和共享解析函数嵌入单文件 JavaScript 导出。"""

import json
from pathlib import Path


TEMPLATES = Path(__file__).parent
CORE_IMPORT = "import { createLibreTV, AdapterRuleError, PageFetchError, inputError, sensitiveParameter } from './libretv_core.mjs';"


def render_javascript(template_name, spec):
    template = (TEMPLATES / template_name).read_text(encoding="utf-8")
    core = (TEMPLATES / "libretv_core.mjs").read_text(encoding="utf-8")
    bundled_core = "\n".join(line.removeprefix("export ") for line in core.splitlines())
    data = json.dumps(spec.model_dump(), ensure_ascii=False)
    return template.replace(CORE_IMPORT, bundled_core, 1).replace(
        "const SPEC = null;", "const SPEC = JSON.parse(" + json.dumps(data, ensure_ascii=False) + ");", 1,
    )
