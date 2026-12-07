import type { Run } from "../api/contracts";
import { active, statusLabels, type LocalActivity } from "./run-status";

const stages = [
  { key: "homepage", label: "首页" },
  { key: "search", label: "搜索" },
  { key: "search_results", label: "搜索结果" },
  { key: "episodes", label: "播放剧集" },
  { key: "completed", label: "解析完成" },
];

type Props = {
  run: Run | null;
  busy: string;
  localActivity: LocalActivity | null;
  hasSavedRules: boolean;
};

export function TaskProgress({
  run: progressRun,
  busy,
  localActivity,
  hasSavedRules,
}: Props) {
  return (
    <footer
      className={`sa-progress-bar ${active(progressRun) ? "is-running" : ""}`}
      aria-label="解析进度"
    >
      <div className="sa-progress-current" role="status">
        {busy ? (
          <>
            <i className="is-working" />
            {busy}
          </>
        ) : localActivity && !active(progressRun) ? (
          <>
            <i className={localActivity.failed ? "is-error" : ""} />
            <span>{localActivity.label}</span>
          </>
        ) : progressRun ? (
          <>
            <i
              className={
                active(progressRun)
                  ? "is-working"
                  : progressRun.status === "failed"
                    ? "is-error"
                    : ""
              }
            />
            <span>
              {progressRun.progress?.label ||
                statusLabels[progressRun.status] ||
                progressRun.status}
              {progressRun.progress &&
              ["failed", "cancelled", "interrupted"].includes(
                progressRun.status,
              )
                ? ` · ${statusLabels[progressRun.status]}`
                : ""}
            </span>
          </>
        ) : (
          <>
            <i />
            就绪
          </>
        )}
      </div>
      {progressRun?.progress &&
        !busy &&
        (!localActivity || active(progressRun)) && (
          <ol className="sa-progress-stages">
            {stages.map((stage) => (
              <li
                key={stage.key}
                className={`${progressRun.progress?.completed_stages.includes(stage.key) ? "is-complete" : ""} ${progressRun.progress?.stage === stage.key ? "is-current" : ""} ${progressRun.progress?.skipped_stages.includes(stage.key) ? "is-skipped" : ""}`}
                aria-current={
                  progressRun.progress?.stage === stage.key
                    ? "step"
                    : undefined
                }
              >
                {stage.label}
              </li>
            ))}
          </ol>
        )}
      <span className="sa-progress-note">
        {busy
          ? "脚本执行"
          : localActivity && !active(progressRun)
            ? "本地脚本 · 无需 AI"
            : progressRun?.progress?.stage === "reusing" ||
                progressRun?.reused
              ? "复用本地规则 · 无需 AI"
              : hasSavedRules
                ? "本地规则已保存"
                : "站点解析 Agent"}
      </span>
    </footer>
  );
}
