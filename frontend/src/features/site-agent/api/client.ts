import type {
  Adapter,
  AdapterFile,
  Config,
  Payload,
  Repair,
  Run,
} from "./contracts";

const root = "/api/v1/site-agent";

async function request<T>(
  path: string,
  body?: unknown,
  signal?: AbortSignal,
): Promise<T> {
  const response = await fetch(root + path, {
    method: body === undefined ? "GET" : "POST",
    headers:
      body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal,
  });
  if (!response.ok) {
    let detail = `请求失败（HTTP ${response.status}），请检查后端服务。`;
    try {
      const data = await response.json();
      if (typeof data.detail === "string") detail = data.detail;
    } catch {
      /* 保留 HTTP 状态。 */
    }
    throw new Error(detail);
  }
  return response.json() as Promise<T>;
}
export const errorMessage = (error: unknown) =>
  error instanceof Error ? error.message : "请求失败，请检查后端服务。";

export function getConfig(signal?: AbortSignal) {
  return request<Config>("/config", undefined, signal);
}

export function listAdapters(signal?: AbortSignal) {
  return request<Adapter[]>("/adapters", undefined, signal);
}

export function listRuns(signal?: AbortSignal) {
  return request<Run[]>("/runs", undefined, signal);
}

export function getRun(id: string, signal?: AbortSignal) {
  return request<Run>(`/runs/${id}`, undefined, signal);
}

export function startRun(site: string, keyword: string) {
  return request<Run>("/runs", { site_url: site, keyword });
}

export function cancelRun(id: string) {
  return request(`/runs/${id}/cancel`, {});
}

export function callAdapter<T>(id: string, payload: Payload) {
  return request<T | Repair>(`/adapters/${id}/call`, payload);
}

export function adapterFileUrl(id: string, kind: AdapterFile) {
  return `${root}/adapters/${encodeURIComponent(id)}/files/${kind}`;
}

export async function readAdapterFile(
  id: string,
  kind: AdapterFile,
  signal: AbortSignal,
) {
  const response = await fetch(adapterFileUrl(id, kind), { signal });
  if (!response.ok)
    throw new Error(
      `文件读取失败（HTTP ${response.status}），请重试或重新选择站点。`,
    );
  return response.text();
}
