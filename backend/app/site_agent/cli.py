"""JSON 命令行：stdout 只输出最终 JSON，可选事件在 stderr 输出 JSON Lines。"""

import argparse
import json
from pathlib import Path
import sys
import time

from dotenv import load_dotenv

from .adapters.scripts import call_adapter
from .agent.runtime import SiteAgentService
from .config import SiteSettings
from .schemas import RunRequest


def output(value):
    print(json.dumps(value, ensure_ascii=False, indent=2), flush=True)


class JSONParser(argparse.ArgumentParser):
    def error(self, message):
        output({"status": "failed", "error": message})
        raise SystemExit(2)


def script_main(execute):
    """保存的函数脚本直接调用此 JSON 参数入口，不需要读取 recipe 或 AI 配置。"""
    parser = JSONParser(description="调用本地站点函数，返回 JSON")
    parser.add_argument("operation", choices=["workflow", "search", "detail", "line", "resolve"])
    parser.add_argument("value", help="搜索关键词，或详情/集数页面 URL")
    parser.add_argument("--page", type=int, default=1)
    parser.add_argument("--result-index", type=int, default=0)
    parser.add_argument("--line-id", default="")
    args = parser.parse_args()
    try:
        arguments = {"keyword": args.value, "url": args.value, "page": args.page, "result_index": args.result_index}
        # 旧版保存脚本不接受 line_id；普通调用保持兼容，显式选线时才传入。
        if args.line_id:
            arguments["line_id"] = args.line_id
        output(execute(args.operation, **arguments))
    except Exception as error:
        output({"status": "failed", "operation": args.operation, "error": str(error)[:1000]})
        raise SystemExit(1) from None


def adapter_main(recipe_path: Path | None = None):
    """兼容旧版下载入口；新版 adapter.py 自身包含函数且无需 recipe.json。"""
    if recipe_path is None:
        raise ValueError("请直接运行保存的 adapter.py。")
    data = json.loads(recipe_path.read_text(encoding="utf-8"))
    if data.get("format_version", 1) < 2:
        from .adapters.script_template import SiteScript
        def execute(operation, **kwargs):
            adapter = SiteScript(data["spec"])
            if operation == "workflow":
                return adapter.workflow(kwargs["keyword"], kwargs["page"], kwargs["result_index"])
            if operation == "search":
                return adapter.search(kwargs["keyword"], kwargs["page"])
            return getattr(adapter, operation)(kwargs["url"])
    else:
        def execute(operation, **kwargs):
            return call_adapter(data, operation, root=recipe_path.parent.parent.parent, **kwargs)
    script_main(execute)


def main():
    parser = JSONParser(description="网址 → 搜索 → 详情 → 线路/集数，成功后保存函数脚本")
    parser.add_argument("site_url")
    parser.add_argument("--keyword", default="租借女友")
    parser.add_argument("--workflow", action="store_true", help="显式执行搜索和首条详情；默认仅搜索")
    parser.add_argument("--events", action="store_true", help="在 stderr 输出 JSONL 事件")
    args = parser.parse_args()
    # 与开发服务读取同一配置，配置值不回显、不进入脚本和结果。
    load_dotenv(Path(__file__).resolve().parents[3] / ".env")
    service = None
    try:
        service = SiteAgentService(SiteSettings.from_env())
        run = service.start(RunRequest(site_url=args.site_url, keyword=args.keyword, operation="workflow" if args.workflow else "search"))
        count = 0
        while True:
            state = service.store.get_run(run["id"])
            if args.events:
                for event in state["events"][count:]:
                    print(json.dumps(event, ensure_ascii=False), file=sys.stderr, flush=True)
            count = len(state["events"])
            if state["status"] not in ("queued", "running"):
                output({k: v for k, v in state.items() if k != "events"})
                if state["status"] != "succeeded":
                    raise SystemExit(1)
                break
            time.sleep(.5)
    except KeyboardInterrupt:
        if service and "run" in locals():
            service.cancel(run["id"])
        output({"status": "cancelled", "error": "已请求取消。"})
        raise SystemExit(130) from None
    except (ValueError, RuntimeError) as error:
        output({"status": "failed", "error": str(error)[:1000]})
        raise SystemExit(1) from None
    finally:
        if service:
            service.close()


if __name__ == "__main__":
    main()
