"""首次由模型走通各步骤，随后执行本地函数；结构失效时修订并重试原请求。"""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import threading
from urllib.parse import urlsplit

from pydantic import ValidationError
from playwright.sync_api import Error as BrowserError

from ..adapters.scripts import SiteAdapter, call_adapter, persist_adapter
from ..config import SiteSettings
from ..errors import AdapterRuleError
from ..network.browser import BrowserSession, public_url
from ..network.transport import PageFetchError, page_session
from ..schemas import RunRequest, SiteSpec, AdapterCall
from ..sources.libretv import libretv_spec
from ..store import Store
from .provider import ModelClient, ModelError
from .tools import SYSTEM_PROMPT, TOOLS


class BusyError(RuntimeError):
    pass


class Cancelled(RuntimeError):
    pass


STAGE_LABELS = {
    "homepage": "正在解析站点首页",
    "api": "正在检查站点接口",
    "search": "正在解析搜索",
    "search_results": "正在解析搜索结果",
    "episodes": "正在解析播放剧集",
    "validating": "正在验证解析规则",
    "reusing": "复用已有规则",
    "completed": "解析完成",
}
EXPLORATION_STAGES = ("homepage", "api", "search", "search_results", "episodes", "validating")


class SiteAgentService:
    def __init__(self, settings: SiteSettings, *, model=None, browser_factory=BrowserSession):
        self.settings = settings
        self.store = Store(settings.data_dir)
        self.model = model or (ModelClient(settings.provider) if settings.provider else None)
        self.browser_factory = browser_factory
        self.page_factory = None if browser_factory is BrowserSession else browser_factory
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="site-agent")
        self._slot = threading.BoundedSemaphore(1)
        self._call_slot = threading.BoundedSemaphore(1)
        self._start_lock = threading.Lock()
        self._cancel: dict[str, threading.Event] = {}

    def _upgrade(self, data):
        # 老版本只有通用入口。按原规则生成带函数的新版，保留原文件和人工验证来源。
        if data and data.get("format_version", 1) < 5 and data.get("status", "ready") == "ready":
            return persist_adapter(self.store, SiteSpec.model_validate(data["spec"]), data["validation"],
                                   source=data.get("source", "legacy_upgrade"),
                                   source_site_url=data.get("source_site_url"), previous_id=data["id"])
        return data

    def start(self, request: RunRequest, *, repair_of=None, resume_request=None):
        # 将去重检查和任务创建串行化，避免多个点击同时通过检查。
        with self._start_lock:
            return self._start(request, repair_of=repair_of, resume_request=resume_request)

    def _start(self, request: RunRequest, *, repair_of=None, resume_request=None):
        parsed = urlsplit(request.site_url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("请输入没有内嵌凭据的 HTTP(S) 站点地址。")
        existing = self.store.find_adapter(request.site_url)
        # 旧版本的失败请求抵达时，若新版本已修复成功，应先重放新规则。
        if (repair_of and existing and existing["id"] != repair_of
                and existing.get("status", "ready") == "ready"):
            repair_of = None
        cached = not repair_of and existing and existing.get("status", "ready") == "ready"
        repair_of = repair_of or (existing["id"] if existing and not cached else None)
        pending = next((run for run in self.store.list_runs()
                        if run["status"] in ("queued", "running")
                        and self.store.same_site(run["site_url"], request.site_url)), None)
        if pending:
            operation = (resume_request or {}).get("operation", request.operation)
            if (pending.get("keyword") != request.keyword or pending.get("operation", "search") != operation
                    or pending.get("resume_request") != resume_request):
                raise BusyError("该站点正在处理另一个请求，请待当前任务完成后重试。")
            return pending
        if not cached:
            if self.model is None and not libretv_spec(request.site_url):
                raise ModelError("请先配置 AI_BASE_URL、AI_API_KEY 和 AI_MODEL，再接入或修复站点。")
            public_url(request.site_url)
        if not self._slot.acquire(blocking=False):
            raise BusyError("已有流程正在执行，请等待完成或取消。")
        try:
            existing = self._upgrade(existing) if cached else existing
            run = self.store.create_run({**request.model_dump(), "repair_of": repair_of,
                                         "resume_request": resume_request, "test_keyword": (existing or {}).get("validation", {}).get("keyword", request.keyword) if repair_of else request.keyword, "operation": (resume_request or {}).get("operation", request.operation),
                                         "reused": bool(cached),
                                         "progress": {"stage": "reusing" if cached else "homepage",
                                                      "label": "等待执行本地查询" if cached else "等待解析站点",
                                                      "completed_stages": [], "skipped_stages": []}})
            cancel = threading.Event()
            self._cancel[run["id"]] = cancel
            self.executor.submit(self._run, run, cancel, existing if cached else None)
            return run
        except Exception:
            self._slot.release()
            raise

    def cancel(self, id_):
        run = self.store.get_run(id_)
        if run["status"] in ("queued", "running"):
            if flag := self._cancel.get(id_):
                flag.set()
            self.store.event(id_, "cancel_requested", "已请求取消；当前网络操作结束后停止。")
        return self.store.get_run(id_)

    def close(self):
        for flag in list(self._cancel.values()):
            flag.set()
        self.executor.shutdown(wait=False, cancel_futures=True)

    @staticmethod
    def check_cancel(cancel):
        if cancel.is_set():
            raise Cancelled()

    def _progress(self, run, stage, *, complete=False, label=None, reset=False, skipped=(), changes=None):
        """只记录实际开始或完成的阶段，不根据轮数和耗时推算百分比。"""
        previous = {} if reset else run.get("progress", {})
        completed = list(previous.get("completed_stages", []))
        if not complete and stage in completed:
            completed.remove(stage)
        if complete and stage not in completed:
            completed.append(stage)
        omitted = list(dict.fromkeys([*previous.get("skipped_stages", []), *skipped]))
        omitted = [item for item in omitted if item not in completed and item != stage]
        progress = {"stage": stage, "label": label or STAGE_LABELS[stage],
                    "completed_stages": completed, "skipped_stages": omitted}
        run["progress"] = progress
        # 先保留阶段证据，再发布终态，终态读取不会缺少最后一个阶段事件。
        self.store.event(run["id"], "progress", progress["label"], progress)
        self.store.update_run(run["id"], progress=progress, **(changes or {}))

    def _complete_progress(self, run, *, local=False, **changes):
        completed = run.get("progress", {}).get("completed_stages", [])
        skipped = [stage for stage in EXPLORATION_STAGES if stage not in completed]
        self._progress(run, "completed", complete=True, skipped=skipped,
                       label="本地查询完成" if local else "解析完成", changes=changes)

    def _network_observation(self, browser, run, result):
        # 老测试浏览器与历史集成可不具备网络观察工具。
        if not hasattr(browser, "inspect_requests"):
            return result
        self._progress(run, "api")
        try:
            observation = browser.inspect_requests()
        except (ValueError, RuntimeError, BrowserError):
            return {**result, "network": {"error": "接口观察暂不可用，请继续验证网页规则。"}}
        self._progress(run, "api", complete=True)
        return {**result, "network": observation}

    def _step(self, run, cancel, data):
        self.check_cancel(cancel)
        self.store.event(run["id"], "workflow_step", f'固定函数完成：{data["stage"]}', data)
        # 最终验证中的重放属于验证阶段，不重复声称进入首次探索。
        if run.get("progress", {}).get("stage") == "validating":
            return
        stage = {"search": "search", "search_results": "search_results",
                 "detail": "episodes", "line": "episodes", "lines": "episodes",
                 "episodes": "episodes", "resolve": "episodes", "playback": "episodes"}.get(data["stage"])
        if stage:
            label = "正在执行本地搜索" if run.get("reused") and stage == "search" else None
            self._progress(run, stage, complete=True, label=label)

    def _invoke(self, data, request, *, run=None, cancel=None):
        on_step = (lambda value: self._step(run, cancel, value)) if run else None
        return call_adapter(data, root=self.store.root, browser_factory=self.page_factory, on_step=on_step, **request.model_dump())

    @contextmanager
    def _candidate(self, spec, browser):
        # 浏览器探索与脚本的日常 HTTP 运行分开验证，不能凭 DOM 可见就声称 HTTP 可用。
        shared = browser if spec.page_transport == "browser" else None
        with page_session(spec.model_dump(), shared) as pages:
            yield SiteAdapter(spec, pages)

    def _validate(self, spec, browser, run, cancel, observations):
        with self._candidate(spec, browser) as adapter:
            return self._validate_with_adapter(spec, adapter, run, cancel, observations)

    def _validate_with_adapter(self, spec, adapter, run, cancel, observations):
        if observations.get("spec") != spec.model_dump() or not observations.get("detail"):
            raise ValueError("必须先用相同规则完成 test_search → test_detail，再保存脚本。")
        test_keyword = run.get("test_keyword", run["keyword"])
        workflow = adapter.workflow(test_keyword, on_step=lambda value: self._step(run, cancel, value))
        if not workflow["search"]["items"]:
            raise ValueError("测试关键词没有提取到结果，无法验证详情和线路函数。")
        details = [workflow["detail"]]
        for item in workflow["search"]["items"][1:2]:
            self.check_cancel(cancel)
            details.append(adapter.detail(item["url"]))
        warnings = [] if len(details) == 2 else ["只有一个搜索结果，尚未验证跨作品通用性。"]
        if not spec.playback_rules:
            warnings.append("尚未保存固定播放规则；点击集数仍使用浏览器嗅探。")
        playback = []
        for source in spec.playback_rules:
            samples = [item for item in observations.get("playback", {}).values()
                       if (item["source"] if item["source"] in spec.playback_rules else "*") == source]
            samples = list({item["page_url"]: item for item in samples}.values())
            if source == "*":
                # 默认规则也要证明同一来源跨集复用，不能拿两条不同线路各一集凑数。
                groups = {}
                for sample in samples:
                    groups.setdefault(sample["source"], []).append(sample)
                samples = max(groups.values(), key=len, default=[])
            if len(samples) < 2:
                raise ValueError(f"播放规则 {source} 必须通过 test_playback 验证同来源两个不同集数。")
            for sample in samples[:2]:
                self.check_cancel(cancel)
                media = adapter.resolve(sample["page_url"])
                self._check_playback(media)
                playback.append(media)
                if media.get("verification_error"):
                    warnings.append(f"{media['source']} 第 {media['episode_number']} 集地址已解码，但清单未验证：{media['verification_error']}")
        # 修复必须同时验证造成失败的那次请求，不能用另一个作品的成功掩盖问题。
        result = workflow if run["operation"] == "workflow" else workflow["search"]
        if resume := run.get("resume_request"):
            request = AdapterCall.model_validate(resume)
            if request.operation == "workflow" and request.keyword == test_keyword and request.page == 1 and request.result_index == 0:
                result = workflow
            elif request.operation == "workflow":
                result = adapter.workflow(request.keyword, request.page, request.result_index)
            elif request.operation == "search":
                result = adapter.search(request.keyword, request.page)
            elif request.operation in ("detail", "line"):
                result = getattr(adapter, request.operation)(request.url, request.line_id)
            else:
                result = adapter.resolve(request.url)
                self._check_playback(result)
        validation = {"keyword": test_keyword, "search_count": len(workflow["search"]["items"]),
                      "detail_count": len(details), "warnings": warnings, "stages": ["search", "search_results", "detail", "lines", "episodes"],
                      "scope": "已验证搜索、详情、线路和集数页面地址；未验证真实媒体播放或整集完整性。"}
        search_results = [workflow["search"]]
        if resume and request.operation == "search":
            search_results.append(result)
        elif resume and request.operation == "workflow":
            search_results.append(result["search"])
        # 修复原请求的回退证据同样有效，不能只看历史验证关键词的接口成功。
        search_evidence = next((item for item in search_results
                                if item.get("transport") == "html" and item.get("api_fallback")),
                               search_results[-1])
        if "transport" in search_evidence:
            validation["search_transport"] = search_evidence["transport"]
        if search_evidence.get("api_fallback"):
            validation["api_fallback"] = search_evidence["api_fallback"]
        if (getattr(spec, "search_api", None) is not None
                and search_evidence.get("transport") == "html"
                and search_evidence.get("api_fallback")):
            # 已实际验证过 HTML，落盘只保留可用路径，避免每次先请求失败接口。
            spec = spec.model_copy(update={"search_api": None})
            warnings.append("接口无法独立复用，已仅保存网页搜索规则。")
        if playback:
            validation["stages"].append("playback")
            validation.update(playback_samples=playback, playback_rule_sources=list(spec.playback_rules),
                              scope="已验证搜索、详情、线路、集数及固定播放规则的两集采样；未验证视频解码或整集完整性。")
        self.check_cancel(cancel)
        saved = persist_adapter(self.store, spec, validation, source_site_url=run["site_url"], previous_id=run.get("repair_of"))
        return {"adapter_id": saved["id"], "validation": validation, "workflow": result if run["operation"] == "workflow" else None, "result": result}

    @staticmethod
    def _check_playback(media):
        if not media.get("resolved") or not media.get("rule_reused"):
            raise ValueError("必须通过固定规则取得真实媒体地址，不能以浏览器嗅探代替规则验证。")

    def _explore(self, run, cancel):
        if self.model is None:
            raise ModelError("本地脚本解析失败，需要配置 AI 接口后修复。")
        id_ = run["id"]
        self.store.event(id_, "started", "开始由 Agent 探索，逐步执行搜索、详情、线路和集数解析。")
        messages = [{"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": json.dumps({"site_url": run["site_url"], "test_keyword": run.get("test_keyword", run["keyword"])}, ensure_ascii=False)}]
        if run.get("repair_of"):
            old = self.store.adapter(run["repair_of"])
            path = self.store.root / "adapters" / old["id"] / "adapter.py"
            script = path.read_text(encoding="utf-8") if path.is_file() else None
            messages.append({"role": "user", "content": json.dumps({"repair_previous_rule": old["spec"], "previous_script": script,
                             "reported_error": old.get("last_error"), "failed_request": run.get("resume_request")}, ensure_ascii=False)})
        initial_count = len(messages)
        observations = {}
        homepage_seen = False
        if run.get("progress", {}).get("skipped_stages"):
            self._progress(run, "homepage", reset=True, label="准备修复失效规则")
        with self.browser_factory() as browser:
            for step in range(self.settings.max_steps):
                self.check_cancel(cancel)
                self.store.event(id_, "model", f"第 {step + 1} 轮：模型选择下一步操作。")
                message = self.model.complete(messages, TOOLS)
                self.check_cancel(cancel)
                messages.append(message)
                calls = message.get("tool_calls") or []
                if not isinstance(calls, list) or len(calls) > 6:
                    raise ModelError("模型返回的工具调用格式错误或超过单轮限制。")
                if not calls:
                    self.store.event(id_, "explanation", str(message.get("content") or "模型没有继续调用工具。")[:4000])
                    raise ValueError("模型已结束，但没有走通并保存完整解析脚本。请查看执行说明。")
                for call in calls:
                    self.check_cancel(cancel)
                    name = call.get("function", {}).get("name", "")
                    self.store.event(id_, "tool_start", f"执行 {name}")
                    tool_stage = {"submit_search": "search", "inspect_requests": "api",
                                  "test_search": "search", "test_detail": "episodes",
                                  "inspect_player": "episodes", "test_playback": "episodes",
                                  "validate_adapter": "validating"}.get(name)
                    if name == "open_page" and not homepage_seen:
                        tool_stage = "homepage"
                    if name == "test_search":
                        # 新候选搜索规则必须重新证明后续详情与验证阶段。
                        progress = run.get("progress", {})
                        run["progress"] = {**progress, "completed_stages": [
                            item for item in progress.get("completed_stages", [])
                            if item not in ("search", "search_results", "episodes", "validating")
                        ]}
                    if tool_stage:
                        self._progress(run, tool_stage)
                    try:
                        args = json.loads(call["function"]["arguments"])
                        if not isinstance(args, dict):
                            raise ValueError("工具参数必须是 JSON 对象。")
                        if name == "open_page":
                            result = browser.open(args["url"])
                        elif name == "select_elements":
                            result = browser.select(args["selector"])
                        elif name == "submit_search":
                            result = browser.submit(args["selector"], args["keyword"])
                        elif name == "inspect_requests":
                            if not hasattr(browser, "inspect_requests"):
                                raise ValueError("当前浏览器不支持接口观察，请继续验证网页规则。")
                            result = browser.inspect_requests()
                        elif name == "inspect_player":
                            result = browser.resolve(args["url"])
                        elif name == "test_search":
                            observations.clear()
                            spec = SiteSpec.model_validate(args)
                            with self._candidate(spec, browser) as adapter:
                                search = adapter.search(run.get("test_keyword", run["keyword"]))
                            self._progress(run, "search", complete=True)
                            self._progress(run, "search_results")
                            if not search["items"]:
                                raise ValueError("测试搜索没有提取到结果，请检查关键词和选择器。")
                            observations.update(spec=spec.model_dump(), search=search)
                            result = {"stage": "search_results", **search}
                        elif name == "test_detail":
                            if args["url"] not in [i["url"] for i in observations.get("search", {}).get("items", [])]:
                                raise ValueError("必须先 test_search，并使用其 JSON 列表中的详情地址。")
                            observations.pop("detail", None)
                            with self._candidate(SiteSpec.model_validate(observations["spec"]), browser) as adapter:
                                detail = adapter.detail(args["url"], args.get("line_id", ""))
                            observations["detail"] = detail
                            # 同一规则可在不同作品上采样；test_search 改规则时才清空证据。
                            result = {"stage": "detail", **detail}
                        elif name == "test_playback":
                            allowed = [episode["url"] for line in observations.get("detail", {}).get("lines", []) for episode in line["episodes"]]
                            if args["url"] not in allowed:
                                raise ValueError("必须使用 test_detail 已返回的集数地址验证播放规则。")
                            with self._candidate(SiteSpec.model_validate(observations["spec"]), browser) as adapter:
                                result = adapter.resolve(args["url"])
                            self._check_playback(result)
                            observations.setdefault("playback", {})[args["url"]] = result
                        elif name == "validate_adapter":
                            result = self._validate(SiteSpec.model_validate(args), browser, run, cancel, observations)
                        else:
                            raise ValueError("工具不在白名单中。")
                    except Cancelled:
                        raise
                    except (ValueError, KeyError, TypeError, BrowserError, RuntimeError) as error:
                        if name == "test_search" and isinstance(error, AdapterRuleError):
                            self._progress(run, "search_results")
                        detail = "; ".join(".".join(str(x) for x in e["loc"]) + ": " + e["msg"] for e in error.errors(include_input=False)) if isinstance(error, ValidationError) else str(error)[:1000]
                        result = {"error": detail, "stage": name}
                    if "error" not in result:
                        finished_stage = "search_results" if name == "test_search" else tool_stage
                        if finished_stage:
                            self._progress(run, finished_stage, complete=True)
                        if name == "open_page":
                            homepage_seen = True
                        if name in ("open_page", "submit_search"):
                            result = self._network_observation(browser, run, result)
                    self.store.event(id_, "tool_result", f"{name} 完成" if "error" not in result else f"{name} 失败，可根据错误修订", result)
                    if name == "validate_adapter" and "adapter_id" in result:
                        self._complete_progress(run, status="succeeded", adapter_id=result["adapter_id"], result=result["result"], workflow=result["workflow"])
                        self.store.event(id_, "completed", "完整流程已验证，函数脚本已保存。原请求已返回 JSON。", result)
                        return
                    messages.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps(result, ensure_ascii=False)})
                if len(messages) > 30 or sum(len(json.dumps(m, ensure_ascii=False)) for m in messages) > 120_000:
                    boundaries = [i for i, m in enumerate(messages) if i >= initial_count and m["role"] == "assistant"]
                    if len(boundaries) > 3:
                        messages = messages[:initial_count] + messages[boundaries[-3]:]
        raise ValueError("已达到模型执行轮数上限，尚未走通完整解析流程。")

    def _connect_libretv(self, run, cancel, spec):
        """先验证本站已知的公开协议，再交付与普通站点相同的脚本。"""
        adapter = SiteAdapter(spec, None)
        self._progress(run, "api", label="正在读取 MQTV 公开接口")
        self.check_cancel(cancel)
        self._progress(run, "search")
        search = adapter.search(run["keyword"])
        self.check_cancel(cancel)
        self._progress(run, "api", complete=True)
        self._progress(run, "search", complete=True)
        self._progress(run, "search_results", complete=True)
        if not search["items"]:
            raise ValueError("MQTV 接口已响应，但这个关键词没有作品可用于验证接入。请换一个关键词。")
        self._progress(run, "episodes")
        # 聚合搜索的个别来源可能临时失败。用少量结果验证完整查询链。
        last_error = None
        for selected in search["items"][:4]:
            self.check_cancel(cancel)
            try:
                detail = adapter.detail(selected["url"])
            except PageFetchError as error:
                last_error = error
                continue
            break
        else:
            raise PageFetchError(f"MQTV 搜索已返回结果，但采样作品的详情暂时不可用。{last_error}")
        self.check_cancel(cancel)
        self._progress(run, "episodes", complete=True)
        self._progress(run, "validating")
        result = search
        if run.get("resume_request"):
            request = AdapterCall.model_validate(run["resume_request"])
            operation = request.operation
            if operation == "search":
                result = adapter.search(request.keyword, request.page)
            elif operation == "workflow":
                result = adapter.workflow(request.keyword, request.page, request.result_index)
            elif operation == "resolve":
                result = adapter.resolve(request.url)
            else:
                result = getattr(adapter, operation)(request.url, request.line_id)
        elif run["operation"] == "workflow":
            result = {"schema_version": 2, "site_url": spec.base_url, "keyword": run["keyword"],
                      "search": search, "selected_result": selected,
                      "detail": detail, "address_type": "episode_page"}
        validation = {"keyword": run["keyword"], "search_count": len(search["items"]), "detail_count": 1,
                      "search_transport": "json_api", "stages": ["search", "search_results", "detail", "lines", "episodes"],
                      "scope": "已验证 MQTV 公开搜索接口及一部作品的线路、集数。", "warnings": []}
        self.check_cancel(cancel)
        saved = persist_adapter(self.store, spec, validation, source="libretv_api",
                                source_site_url=run["site_url"], previous_id=run.get("repair_of"))
        self._progress(run, "validating", complete=True)
        self._complete_progress(run, status="succeeded", adapter_id=saved["id"], result=result,
                                workflow=result if run["operation"] == "workflow" else None)
        self.store.event(run["id"], "completed", "公开接口验证完成，已保存 MQTV 解析脚本。")

    def _run(self, run, cancel, cached):
        id_ = run["id"]
        try:
            self.check_cancel(cancel)
            self.store.update_run(id_, status="running")
            if cached:
                self._progress(run, "reusing", complete=True)
                self.store.event(id_, "reused", "命中本地函数脚本，按本次操作执行；搜索只返回结果列表。", {"adapter_id": cached["id"]})
                try:
                    request = (AdapterCall.model_validate(run["resume_request"]) if run.get("resume_request")
                               else AdapterCall(operation=run["operation"], keyword=run["keyword"]))
                    stage = "search" if request.operation in ("search", "workflow") else "episodes"
                    self._progress(run, stage, label="正在执行本地搜索" if stage == "search" else "正在执行本地解析函数")
                    result = self._invoke(cached, request, run=run, cancel=cancel)
                except AdapterRuleError as error:
                    self.store.stale(cached["id"], str(error))
                    run.update(repair_of=cached["id"], reused=False, test_keyword=cached["validation"].get("keyword", run["keyword"]),
                               resume_request=request.model_dump())
                    self.store.update_run(id_, repair_of=run["repair_of"], reused=False, test_keyword=run["test_keyword"], resume_request=run["resume_request"])
                    self.store.event(id_, "repair", "脚本出现解析错误，交给 AI 修订并重试本次流程。", {"error": str(error), "request": run["resume_request"]})
                else:
                    self.check_cancel(cancel)
                    if run["operation"] == "search":
                        self._progress(run, "search", complete=True, label="本地搜索已完成")
                        self._progress(run, "search_results", complete=True, label="已取得本地搜索结果")
                    self._complete_progress(run, local=True, status="succeeded", adapter_id=cached["id"], result=result, workflow=result if run["operation"] == "workflow" else None)
                    self.store.event(id_, "completed", "本地函数流程执行完成，没有调用 AI。", result)
                    return
            if spec := libretv_spec(run["site_url"]):
                self._connect_libretv(run, cancel, spec)
            else:
                self._explore(run, cancel)
        except Cancelled:
            self.store.update_run(id_, status="cancelled")
            self.store.event(id_, "cancelled", "任务已取消。")
        except (ModelError, ValueError, RuntimeError, BrowserError) as error:
            # 浏览器异常不保留供应商正文、请求头或配置；解析错误保留可修复的位置。
            detail = "站点请求或浏览器执行失败，请检查网络后重试。" if isinstance(error, BrowserError) else str(error)[:1500]
            self.store.update_run(id_, status="failed", error=detail)
            self.store.event(id_, "failed", detail)
        except Exception:
            self.store.update_run(id_, status="failed", error="任务遇到内部异常，未完成解析。")
            self.store.event(id_, "failed", "任务遇到内部异常，未完成解析。")
        finally:
            self._cancel.pop(id_, None)
            self._slot.release()

    def call(self, id_, request):
        data = self.store.adapter(id_)
        data = self.store.find_adapter(data.get("source_site_url") or data["spec"]["base_url"]) or data
        if not self._call_slot.acquire(blocking=False):
            raise BusyError("已有资源查询正在执行，请稍后再试。")
        try:
            data = self._upgrade(data)
            if data.get("status", "ready") == "stale":
                return self._repair(data, request)
            try:
                return self._invoke(data, request)
            except AdapterRuleError as error:
                self.store.stale(data["id"], str(error))
                return self._repair(self.store.adapter(data["id"]), request)
        finally:
            self._call_slot.release()

    def _repair(self, data, request):
        # 搜索失败就用原关键词；详情/播放失败沿用已验证关键词，再重放失败 URL。
        keyword = request.keyword or data["validation"].get("keyword", "租借女友")
        run = self.start(RunRequest(site_url=data.get("source_site_url") or data["spec"]["base_url"], keyword=keyword),
                         repair_of=data["id"], resume_request=request.model_dump())
        return {"status": "repairing", "run_id": run["id"],
                "message": "本地脚本出现解析错误，正在修订；成功后自动重试原请求并返回 JSON，旧版本保留。"}
