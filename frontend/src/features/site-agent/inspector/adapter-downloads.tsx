import type { Adapter } from "../api/contracts";
import { adapterFileUrl } from "../api/client";
import { adapterFiles } from "./adapter-files";

export function adapterDownloads(adapter?: Adapter) {
  if (!adapter) return [];
  return adapterFiles(adapter).map(({ key, download }) => ({
    key,
    label: (
      <a download href={adapterFileUrl(adapter.id, key)}>
        {download}
      </a>
    ),
  }));
}
