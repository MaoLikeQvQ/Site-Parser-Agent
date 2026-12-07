import type { Run } from "../api/contracts";

export const statusLabels: Record<string, string> = {
  queued: "等待执行",
  running: "正在解析",
  succeeded: "解析完成",
  failed: "解析失败",
  cancelled: "已取消",
  interrupted: "已中断",
};

export const active = (run?: Run | null) =>
  !!run && ["queued", "running"].includes(run.status);

export type LocalActivity = { label: string; failed: boolean };
