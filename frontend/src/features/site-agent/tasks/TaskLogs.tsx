import { useState } from "react";
import { Alert, Button, Empty, Select } from "antd";
import type { AgentEvent, Run } from "../api/contracts";
import { DataPreview } from "../inspector/DataPreview";
import { active, statusLabels } from "./run-status";

const logClock = new Intl.DateTimeFormat("zh-CN", {
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hour12: false,
});
const taskClock = new Intl.DateTimeFormat("zh-CN", {
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

function formatRunTime(value: string, formatter = taskClock) {
  const instant = Date.parse(value);
  return Number.isFinite(instant) ? formatter.format(instant) : "";
}

const toolLabels: Record<string, string> = {
  open_page: "打开网页",
  submit_search: "提交搜索",
  inspect_requests: "检查站点接口",
  select_elements: "查看网页元素",
  test_search: "验证搜索结果",
  test_detail: "验证作品和剧集",
  inspect_player: "检查播放器",
  test_playback: "验证媒体地址",
  validate_adapter: "验证解析规则",
};

function logMessage(event: AgentEvent) {
  if (event.kind === "tool_start" && event.message.startsWith("执行 ")) {
    const tool = toolLabels[event.message.slice("执行 ".length)];
    if (tool) return `正在${tool}`;
  }
  if (event.kind === "tool_result") {
    const [name, status] = event.message.split(" ", 2);
    const tool = toolLabels[name];
    if (tool) return status === "完成" ? `${tool}完成` : `${tool}失败`;
  }
  return event.message;
}

function toolError(event: AgentEvent) {
  if (
    event.kind !== "tool_result" ||
    !event.data ||
    typeof event.data !== "object"
  )
    return null;
  const data = event.data as { error?: unknown };
  return typeof data.error === "string" ? data.error : null;
}

function RunLog({
  run,
  onCancel,
}: {
  run: Run;
  onCancel: () => Promise<void>;
}) {
  const [showAll, setShowAll] = useState(false);
  const [openRows, setOpenRows] = useState<Set<number>>(() => new Set());
  const events = run.events ?? [];
  const rows = events.map((event, index) => ({ event, index }));
  const visible = showAll
    ? rows
    : rows.filter(({ event, index }) => {
        if (event.kind === "model" || event.kind === "tool_start") return false;
        if (event.kind === "failed" && event.message === run.error)
          return false;
        const next = events[index + 1];
        return !(
          event.kind === "progress" &&
          next?.kind === "progress" &&
          event.message === next.message
        );
      });
  const hasHidden = visible.length < rows.length;
  const cancelling =
    active(run) && events.some((event) => event.kind === "cancel_requested");

  function toggleDetails(index: number) {
    setOpenRows((rows) => {
      const next = new Set(rows);
      if (next.has(index)) next.delete(index);
      else next.add(index);
      return next;
    });
  }

  return (
    <>
      <div className="sa-task-summary">
        <span className={`sa-task-state is-${run.status}`}>
          {statusLabels[run.status] || run.status}
        </span>
        {active(run) && (
          <Button
            size="small"
            type="text"
            disabled={cancelling}
            onClick={onCancel}
          >
            {cancelling ? "已请求取消" : "取消任务"}
          </Button>
        )}
      </div>
      {run.error && (
        <Alert
          type="error"
          title={run.error}
          showIcon
          className="sa-task-error"
        />
      )}
      {(hasHidden || showAll) && (
        <div className="sa-log-controls">
          <Button
            size="small"
            type="text"
            aria-pressed={showAll}
            onClick={() => setShowAll(!showAll)}
          >
            {showAll ? "仅看关键记录" : "查看全部记录"}
          </Button>
        </div>
      )}
      {visible.length ? (
        <ol className="sa-events" aria-label="执行记录">
          {visible.map(({ event, index }) => {
            const error = toolError(event);
            return (
              <li
                className={`sa-event${error || event.kind === "failed" ? " is-failed" : ""}`}
                key={index}
              >
                <time dateTime={event.at}>
                  {formatRunTime(event.at, logClock)}
                </time>
                <div className="sa-event-content">
                  <span>{logMessage(event)}</span>
                  {error && <div className="sa-event-error">{error}</div>}
                  {event.data != null &&
                    (event.kind !== "progress" || showAll) && (
                      <>
                        <button
                          className="sa-event-details"
                          type="button"
                          aria-expanded={openRows.has(index)}
                          onClick={() => toggleDetails(index)}
                        >
                          {openRows.has(index) ? "收起数据" : "查看数据"}
                        </button>
                        {openRows.has(index) && (
                          <DataPreview title="事件数据" value={event.data} />
                        )}
                      </>
                    )}
                </div>
              </li>
            );
          })}
        </ol>
      ) : (
        <p className="sa-log-empty">
          {active(run) ? "等待执行记录…" : "暂无执行记录"}
        </p>
      )}
    </>
  );
}

type Props = {
  runs: Run[];
  run: Run | null;
  runId: string;
  onSelectRun: (id: string) => void;
  onCancelRun: (id: string) => Promise<void>;
};

export function TaskLogs({ runs, run, runId, onSelectRun, onCancelRun }: Props) {
  return (
    <section className="sa-logs" aria-label="任务日志">
      <Select
        aria-label="选择任务"
        placeholder="暂无任务"
        value={runId || undefined}
        loading={!!runId && run?.id !== runId}
        onSelect={onSelectRun}
        options={runs.map((task) => ({
          value: task.id,
          label: [
            new URL(task.site_url).host,
            task.keyword,
            statusLabels[task.status] || task.status,
            formatRunTime(task.created_at),
          ]
            .filter(Boolean)
            .join(" · "),
        }))}
        showSearch={{ optionFilterProp: "label" }}
      />
      {run && run.id === runId ? (
        <RunLog
          key={run.id}
          run={run}
          onCancel={() => onCancelRun(run.id)}
        />
      ) : (
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description={runId ? "正在读取任务日志…" : "接入任务的记录显示在这里"}
        />
      )}
    </section>
  );
}
