"""FongMi CatVod 宿主使用的 QuickJS 站源导出。"""

import json

from pydantic import ValidationError

from ..schemas import LibreTVSpec
from .javascript import render_javascript


SCRIPT_FILE = "adapter.quickjs.js"
CONFIG_FILE = "quickjs.config.json"


def quickjs_spec(adapter):
    spec = adapter.get("spec", {})
    if adapter.get("status", "ready") == "ready" and spec.get("protocol") == "libretv":
        try:
            return LibreTVSpec.model_validate(spec)
        except ValidationError:
            return None
    return None


def render_quickjs_file(spec, filename):
    if filename == SCRIPT_FILE:
        return render_javascript("quickjs_template.mjs", spec)
    site = {
        "key": "site-agent-mqtv",
        "name": spec.name,
        "type": 3,
        "api": "./" + SCRIPT_FILE,
        "searchable": 1,
        "quickSearch": 1,
        "filterable": 0,
    }
    return json.dumps({"sites": [site]}, ensure_ascii=False, indent=2) + "\n"
