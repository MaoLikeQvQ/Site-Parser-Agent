"""保存带完整函数正文的站点脚本；托管调用与下载脚本使用同一份代码。"""

import hashlib
import importlib.util
import json
from pathlib import Path
from uuid import uuid4

from ..errors import AdapterRuleError
from ..schemas import SiteSpec
from ..store import Store, now
from .javascript import render_javascript
from .script_template import SiteScript


class SiteAdapter(SiteScript):
    """候选规则在 Agent 工具中的试运行入口。"""
    def __init__(self, spec: SiteSpec, browser):
        super().__init__(spec.model_dump(), browser)


def render_script(spec):
    template = Path(__file__).with_name("script_template.py").read_text(encoding="utf-8")
    return template.replace("SPEC = None  # 保存时替换为此站点的规则，不包含 API Key。", "SPEC = " + repr(spec.model_dump()), 1)


def render_node_script(spec):
    """只嵌入声明式规则；Node 直接运行本地模板，不经 Python/API 转发。"""
    return render_javascript("script_template.mjs", spec)


def node_package():
    return json.dumps({"name": "site-agent-adapter", "version": "1.0.0", "private": True,
                       "type": "module", "engines": {"node": ">=22.12"},
                       "dependencies": {"cheerio": "1.2.0"}}, ensure_ascii=False, indent=2) + "\n"


def persist_adapter(store: Store, spec: SiteSpec, validation: dict, *, source="agent", source_site_url=None, previous_id=None):
    id_ = uuid4().hex
    folder = store.root / "adapters" / id_
    folder.mkdir(parents=True)
    script = render_script(spec)
    node_script, package = render_node_script(spec), node_package()
    data = {"id": id_, "format_version": 5, "spec": spec.model_dump(), "validation": validation,
            "node_script_sha256": hashlib.sha256(node_script.encode()).hexdigest(),
            "node_package_sha256": hashlib.sha256(package.encode()).hexdigest(),
            "node_export": {"runtime": "node >=22.12", "transport": "http", "browser_sniff": False,
                            "validation": "同规则导出；仅 validation.node_validation 字段表示实际 Node 运行验证。"},
            "script_sha256": hashlib.sha256(script.encode()).hexdigest(), "source": source, "created_at": now(),
            "status": "ready", "source_site_url": source_site_url or spec.base_url, "previous_id": previous_id}
    try:
        (folder / "recipe.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        (folder / "adapter.py").write_text(script, encoding="utf-8")
        (folder / "adapter.mjs").write_text(node_script, encoding="utf-8")
        (folder / "package.json").write_text(package, encoding="utf-8")
        store.save_adapter(id_, data)
    except Exception:
        for name in ("recipe.json", "adapter.py", "adapter.mjs", "package.json"):
            (folder / name).unlink(missing_ok=True)
        folder.rmdir()
        raise
    return data


def load_script(data, root):
    """只加载本服务保存且内容完整的脚本；不执行网页或模型提交的任意代码。"""
    path = Path(root) / "adapters" / data["id"] / "adapter.py"
    try:
        source = path.read_bytes()
    except OSError:
        raise AdapterRuleError("本地解析脚本缺失或无法读取。") from None
    if hashlib.sha256(source).hexdigest() != data.get("script_sha256"):
        raise AdapterRuleError("本地解析脚本内容与保存版本不一致，需要重新验证。")
    # 编译刚刚核对的同一份字节，避免校验后再次读取发生变化。
    module = importlib.util.module_from_spec(importlib.util.spec_from_file_location("site_script_" + data["id"], path))
    exec(compile(source, str(path), "exec"), module.__dict__)
    return module


def call_adapter(data, operation, *, root, keyword="", url="", page=1, result_index=0, line_id="",
                 browser_factory=None, on_step=None):
    module = load_script(data, root)
    def execute(browser=None):
        return module.execute(operation, keyword=keyword, url=url, page=page, result_index=result_index,
                              line_id=line_id, browser=browser, on_step=on_step)
    if browser_factory is not None:
        with browser_factory() as browser:
            return execute(browser)
    return execute()
