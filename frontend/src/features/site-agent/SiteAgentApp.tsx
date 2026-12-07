import { type FormEvent, useEffect, useRef, useState } from "react";
import { Button, Drawer, Tooltip } from "antd";
import {
  callAdapter,
  cancelRun,
  errorMessage,
  getConfig,
  getRun,
  listAdapters,
  listRuns,
  startRun,
} from "./api/client";
import type {
  Adapter,
  Config,
  Detail,
  LineResult,
  Media,
  Operation,
  Payload,
  Repair,
  Run,
  SearchItem,
} from "./api/contracts";
import {
  Inspector,
  operationLabels,
  type InspectorTab,
} from "./inspector/Inspector";
import { ResourceBrowser } from "./resources/ResourceBrowser";
import { AddSiteDialog } from "./sites/AddSiteDialog";
import { SiteNavigation } from "./sites/SiteNavigation";
import { groupSites, siteIdentity, type SiteGroup } from "./sites/site-group";
import { TaskLogs } from "./tasks/TaskLogs";
import { TaskProgress } from "./tasks/TaskProgress";
import { active, type LocalActivity } from "./tasks/run-status";
import "./site-agent.css";

export default function SiteAgentApp() {
  const [config, setConfig] = useState<Config | null>(null);
  const [adapters, setAdapters] = useState<Adapter[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [adapterId, setAdapterId] = useState("");
  const [runId, setRunId] = useState("");
  const [run, setRun] = useState<Run | null>(null);
  const [site, setSite] = useState("");
  const [keyword, setKeyword] = useState("租借女友");
  const [query, setQuery] = useState("");
  const [items, setItems] = useState<SearchItem[]>([]);
  const [searched, setSearched] = useState(false);
  const [detail, setDetail] = useState<Detail | null>(null);
  const [lineIndex, setLineIndex] = useState(0);
  const [episode, setEpisode] = useState("");
  const [media, setMedia] = useState<Media | null>(null);
  const [results, setResults] = useState<Partial<Record<Operation, unknown>>>(
    {},
  );
  const [operation, setOperation] = useState<Operation>("search");
  const [inspector, setInspector] = useState<InspectorTab>("data");
  const [mobilePane, setMobilePane] = useState<"resources" | InspectorTab>(
    "resources",
  );
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [addOpen, setAddOpen] = useState(false);
  const [starting, setStarting] = useState(false);
  const [busy, setBusy] = useState("");
  const [localActivity, setLocalActivity] = useState<LocalActivity | null>(null);
  const [error, setError] = useState("");
  const [callError, setCallError] = useState("");
  const [copied, setCopied] = useState(false);
  const [pendingSite, setPendingSite] = useState("");
  const requestSequence = useRef(0);
  const selectionEpoch = useRef(0);
  const ownedRun = useRef<{ id: string; epoch: number } | null>(null);
  const appliedRuns = useRef(new Set<string>());
  const repairContext = useRef<{
    runId: string;
    items: SearchItem[];
    detail: Detail | null;
    query: string;
  } | null>(null);
  const groups = groupSites(adapters);
  const selectedGroup = groups.find((group) =>
    group.versions.some((version) => version.id === adapterId),
  );
  const selected = selectedGroup?.adapter;
  const running = runs.some(active);
  const cached = groups.find((group) =>
    group.aliases.includes(siteIdentity(site)),
  );
  const cachedReady = cached && cached.adapter.status !== "stale";
  const progressRun = active(run) ? run : runs.find(active) || run;
  const backgroundId = runs.find(
    (task) => active(task) && task.id !== runId,
  )?.id;
  const searchTransport = results.search as
    | { transport?: string; api_fallback?: string }
    | undefined;

  function clearResult() {
    requestSequence.current += 1;
    setItems([]);
    setSearched(false);
    setDetail(null);
    setMedia(null);
    setEpisode("");
    setLineIndex(0);
    setResults({});
    setOperation("search");
    setBusy("");
    setLocalActivity(null);
    setCallError("");
    setCopied(false);
  }

  function chooseSite(group: SiteGroup) {
    selectionEpoch.current += 1;
    clearResult();
    setAdapterId(group.adapter.id);
    setPendingSite("");
    setSidebarOpen(false);
    setMobilePane("resources");
    const latest = runs.find((task) =>
      group.aliases.includes(siteIdentity(task.site_url)),
    );
    setRunId(latest?.id || "");
  }

  useEffect(() => {
    document.title = "影视站点解析 Agent";
    const controller = new AbortController();
    Promise.all([
      getConfig(controller.signal),
      listAdapters(controller.signal),
      listRuns(controller.signal),
    ])
      .then(([configuration, saved, history]) => {
        if (controller.signal.aborted) return;
        setConfig(configuration);
        setAdapters(saved);
        setRuns(history);
        const first = groupSites(saved)[0];
        if (first) {
          setAdapterId(first.adapter.id);
          setRunId(
            history.find((task) =>
              first.aliases.includes(siteIdentity(task.site_url)),
            )?.id || "",
          );
        } else if (history[0]) setRunId(history[0].id);
      })
      .catch((error) => {
        if (!controller.signal.aborted) setError(errorMessage(error));
      });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    setRun(null);
    if (!runId) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    async function poll() {
      try {
        const current = await getRun(runId, controller.signal);
        if (controller.signal.aborted) return;
        setRun(current);
        setRuns((previous) =>
          [current, ...previous.filter((task) => task.id !== current.id)].slice(
            0,
            50,
          ),
        );
        if (active(current)) timer = setTimeout(poll, 1200);
        else if (current.status === "succeeded" && current.adapter_id) {
          const saved = await listAdapters(controller.signal);
          if (controller.signal.aborted) return;
          setAdapters(saved);
          // 历史任务只更新记录；只有本次发起且用户未切离的任务才接管资源区。
          if (
            ownedRun.current?.id === current.id &&
            ownedRun.current.epoch === selectionEpoch.current
          ) {
            const group = groupSites(saved).find((site) =>
              site.versions.some(
                (version) => version.id === current.adapter_id,
              ),
            );
            if (group) {
              setAdapterId(group.adapter.id);
              setPendingSite("");
            }
          }
        }
      } catch (error) {
        if (!controller.signal.aborted) {
          setError(errorMessage(error));
          timer = setTimeout(poll, 4000);
        }
      }
    }
    void poll();
    return () => {
      controller.abort();
      if (timer) clearTimeout(timer);
    };
  }, [runId]);

  useEffect(() => {
    if (!backgroundId) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    async function pollBackground(id: string) {
      try {
        const current = await getRun(id, controller.signal);
        if (controller.signal.aborted) return;
        setRuns((previous) =>
          previous.map((task) => (task.id === current.id ? current : task)),
        );
        if (active(current)) timer = setTimeout(pollBackground, 1200, id);
        else if (current.status === "succeeded") {
          const saved = await listAdapters(controller.signal);
          if (!controller.signal.aborted) setAdapters(saved);
        }
      } catch {
        if (!controller.signal.aborted)
          timer = setTimeout(pollBackground, 4000, id);
      }
    }
    void pollBackground(backgroundId);
    return () => {
      controller.abort();
      if (timer) clearTimeout(timer);
    };
  }, [backgroundId]);

  function recordResult(key: Operation, value: unknown) {
    setResults((previous) =>
      key === "search"
        ? { search: value }
        : key === "detail"
          ? { search: previous.search, detail: value }
          : key === "line"
            ? { search: previous.search, detail: previous.detail, line: value }
            : { ...previous, resolve: value },
    );
    setOperation(key);
  }

  useEffect(() => {
    if (
      !run ||
      run.status !== "succeeded" ||
      !selectedGroup ||
      !selectedGroup.versions.some(
        (version) => version.id === run.adapter_id,
      ) ||
      ownedRun.current?.id !== run.id ||
      ownedRun.current.epoch !== selectionEpoch.current ||
      appliedRuns.current.has(run.id)
    )
      return;
    appliedRuns.current.add(run.id);
    if (run.workflow) {
      setQuery(run.workflow.keyword);
      setItems(run.workflow.search.items);
      setSearched(true);
      setDetail(run.workflow.detail);
      setResults({ search: run.workflow.search, detail: run.workflow.detail });
    }
    if (run.result !== undefined && run.operation && run.operation in operationLabels) {
      const key = run.operation as Operation;
      recordResult(key, run.result);
      setCallError("");
      const previous =
        repairContext.current?.runId === run.id ? repairContext.current : null;
      if (previous && key !== "search") {
        setItems(previous.items);
        setSearched(true);
        setQuery(previous.query);
        setDetail(previous.detail);
      }
      if (key === "search") {
        setQuery(run.keyword);
        setItems((run.result as { items: SearchItem[] }).items);
        setSearched(true);
        setDetail(null);
        setMedia(null);
      }
      if (key === "detail") {
        setDetail(run.result as Detail);
        setLineIndex(0);
      }
      if (key === "line") {
        const data = run.result as LineResult;
        if (previous?.detail?.url === data.detail_url) {
          const lines = previous.detail.lines.map((line) =>
            line.id === data.line.id ? data.line : line,
          );
          setDetail({ ...previous.detail, lines });
          setLineIndex(
            Math.max(
              0,
              lines.findIndex((line) => line.id === data.line.id),
            ),
          );
        }
      }
      if (key === "resolve") setMedia(run.result as Media);
      if (previous) repairContext.current = null;
    }
  }, [run, adapterId, adapters]);

  async function call<T>(
    label: string,
    payload: Payload,
    apply: (value: T) => void,
    id = selected?.id,
  ) {
    if (!id) return;
    const sequence = ++requestSequence.current;
    setBusy(label);
    setLocalActivity(null);
    setCallError("");
    try {
      const data = await callAdapter<T>(id, payload);
      if (sequence !== requestSequence.current) return;
      if (
        data &&
        typeof data === "object" &&
        "status" in data &&
        data.status === "repairing"
      ) {
        const repair = data as Repair;
        repairContext.current = { runId: repair.run_id, items, detail, query };
        ownedRun.current = { id: repair.run_id, epoch: selectionEpoch.current };
        setRunId(repair.run_id);
        setCallError(repair.message);
        setInspector("logs");
        setAdapters(await listAdapters());
      } else {
        recordResult(payload.operation, data);
        apply(data as T);
        const completed: Record<Operation, string> = {
          search: "搜索完成",
          detail: "详情已读取",
          line: "线路已读取",
          resolve: "播放解析完成",
        };
        setLocalActivity({
          label: completed[payload.operation],
          failed: false,
        });
      }
    } catch (error) {
      if (sequence === requestSequence.current) {
        setCallError(errorMessage(error));
        setLocalActivity({ label: "本次查询失败", failed: true });
      }
    } finally {
      if (sequence === requestSequence.current) setBusy("");
    }
  }

  async function addSite(event: FormEvent) {
    event.preventDefault();
    setError("");
    if (cachedReady) {
      chooseSite(cached);
      setAddOpen(false);
      setQuery(keyword);
      await call<{ items: SearchItem[] }>(
        "正在搜索作品",
        { operation: "search", keyword },
        (data) => {
          setItems(data.items);
          setSearched(true);
        },
        cached.adapter.id,
      );
      return;
    }
    setStarting(true);
    try {
      const created = await startRun(site, keyword);
      selectionEpoch.current += 1;
      clearResult();
      setAdapterId("");
      setPendingSite(site);
      setQuery(keyword);
      ownedRun.current = { id: created.id, epoch: selectionEpoch.current };
      setRuns((previous) => [
        created,
        ...previous.filter((task) => task.id !== created.id),
      ]);
      setRunId(created.id);
      setAddOpen(false);
      setSidebarOpen(false);
      setInspector("logs");
      setMobilePane("resources");
    } catch (error) {
      setError(errorMessage(error));
    } finally {
      setStarting(false);
    }
  }

  function selectLine(index: number) {
    if (!detail) return;
    setLineIndex(index);
    setMedia(null);
    setEpisode("");
    const line = detail.lines[index];
    if (line.episodes_loaded !== false) {
      recordResult("line", { detail_url: detail.url, line });
      return;
    }
    void call<LineResult>(
      "正在读取线路",
      { operation: "line", url: detail.url, line_id: line.id },
      (data) =>
        setDetail((previous) =>
          previous?.url === data.detail_url
            ? {
                ...previous,
                lines: previous.lines.map((item) =>
                  item.id === data.line.id ? data.line : item,
                ),
              }
            : previous,
        ),
    );
  }

  function showInspector(tab: InspectorTab) {
    setInspector(tab);
    setMobilePane(tab);
  }

  function searchWorks(event: FormEvent) {
    event.preventDefault();
    setDetail(null);
    setMedia(null);
    void call<{ items: SearchItem[] }>(
      "正在搜索作品",
      { operation: "search", keyword: query },
      (data) => {
        setItems(data.items);
        setSearched(true);
      },
    );
  }

  function selectWork(url: string) {
    setMedia(null);
    void call<Detail>(
      "正在读取详情",
      { operation: "detail", url },
      (value) => {
        setDetail(value);
        setLineIndex(0);
      },
    );
  }

  function selectEpisode(url: string) {
    setEpisode(url);
    setMedia(null);
    void call<Media>(
      "正在解析播放",
      { operation: "resolve", url },
      setMedia,
    );
  }

  async function copyMedia(url: string) {
    try {
      await navigator.clipboard.writeText(url);
      setCopied(true);
    } catch {
      setCallError("复制失败，请手动复制播放地址。");
    }
  }

  async function cancelTask(id: string) {
    try {
      await cancelRun(id);
    } catch (error) {
      setError(errorMessage(error));
    }
  }

  const siteList = (
    <SiteNavigation
      groups={groups}
      selectedId={selected?.id}
      onSelect={chooseSite}
      onAdd={() => {
        setSidebarOpen(false);
        setAddOpen(true);
      }}
    />
  );

  return (
    <div className="sa-root">
      <header className="sa-toolbar">
        <Button
          className="sa-sidebar-toggle"
          type="text"
          aria-label="打开站点列表"
          onClick={() => setSidebarOpen(true)}
        >
          ☰
        </Button>
        <a className="sa-brand" href="/">
          站点解析 <span>Agent</span>
        </a>
        <div className="sa-toolbar-divider" />
        <h1>
          {selected?.spec.name ||
            (pendingSite ? new URL(pendingSite).host : "资源浏览")}
        </h1>
        <Tooltip title={config?.message}>
          <span
            className={`sa-ai-state ${config?.configured ? "is-ready" : ""}`}
          >
            {config
              ? config.configured
                ? "AI 已连接"
                : "AI 未配置"
              : "连接中"}
          </span>
        </Tooltip>
        <Button type="text" href="/docs" target="_blank" rel="noreferrer">
          API 文档 ↗
        </Button>
      </header>
      <div className="sa-layout">
        <aside className="sa-sidebar">{siteList}</aside>
        <ResourceBrowser
          hiddenOnMobile={mobilePane !== "resources"}
          selected={selected}
          pendingSite={pendingSite}
          query={query}
          items={items}
          searched={searched}
          detail={detail}
          lineIndex={lineIndex}
          episode={episode}
          media={media}
          busy={busy}
          error={error || callError}
          copied={copied}
          searchTransport={searchTransport}
          onAdd={() => setAddOpen(true)}
          onSearch={searchWorks}
          onQueryChange={setQuery}
          onClearError={() => {
            setError("");
            setCallError("");
          }}
          onSelectWork={selectWork}
          onSelectLine={selectLine}
          onSelectEpisode={selectEpisode}
          onCopyMedia={copyMedia}
          onInspectMedia={() => {
            setOperation("resolve");
            showInspector("data");
          }}
        />
        <Inspector
          hiddenOnMobile={mobilePane === "resources"}
          tab={inspector}
          onChange={(tab) => {
            setInspector(tab);
            if (mobilePane !== "resources") setMobilePane(tab);
          }}
          selected={selected}
          operation={operation}
          results={results}
          onOperationChange={setOperation}
          logs={
            <TaskLogs
              runs={runs}
              run={run}
              runId={runId}
              onSelectRun={(id) => {
                setLocalActivity(null);
                setRunId(id);
              }}
              onCancelRun={cancelTask}
            />
          }
        />
      </div>
      <nav className="sa-mobile-navigation" aria-label="工作区切换">
        {(
          [
            { key: "resources", label: "资源" },
            { key: "data", label: "数据" },
            { key: "scripts", label: "脚本" },
            { key: "logs", label: "日志" },
          ] as const
        ).map((tab) => (
          <Button
            type="text"
            key={tab.key}
            aria-pressed={mobilePane === tab.key}
            onClick={() => {
              setMobilePane(tab.key);
              if (tab.key !== "resources") setInspector(tab.key);
            }}
          >
            {tab.label}
          </Button>
        ))}
      </nav>
      <TaskProgress
        run={progressRun}
        busy={busy}
        localActivity={localActivity}
        hasSavedRules={!!selected}
      />
      <Drawer
        title="站点"
        placement="left"
        width={260}
        open={sidebarOpen}
        onClose={() => setSidebarOpen(false)}
        className="sa-site-drawer"
      >
        {sidebarOpen && siteList}
      </Drawer>
      <AddSiteDialog
        open={addOpen}
        site={site}
        keyword={keyword}
        cachedReady={cachedReady}
        running={running}
        starting={starting}
        config={config}
        error={error}
        onSiteChange={setSite}
        onKeywordChange={setKeyword}
        onClose={() => setAddOpen(false)}
        onSubmit={addSite}
      />
    </div>
  );
}
