import type { Adapter } from "../api/contracts";

export type SiteGroup = { adapter: Adapter; versions: Adapter[]; aliases: string[] };

/** HTTP/HTTPS 默认端口视为同站；保留非默认端口和不同子域名。 */
export function siteIdentity(value: string) {
  try {
    const url = new URL(value);
    if (!["http:", "https:"].includes(url.protocol)) return "";
    return `${url.hostname.toLowerCase().replace(/\.$/, "")}:${url.port || "default"}`;
  } catch {
    return "";
  }
}

/** 服务端按新版本在前返回；source/base 两个已知别名连接同一站点。 */
export function groupSites(adapters: Adapter[]): SiteGroup[] {
  const groups: SiteGroup[] = [];
  for (const adapter of adapters) {
    const aliases = [
      ...new Set(
        [adapter.source_site_url, adapter.spec.base_url]
          .filter(Boolean)
          .map((value) => siteIdentity(value!))
          .filter(Boolean),
      ),
    ];
    const matches = groups.filter((group) =>
      group.aliases.some((alias) => aliases.includes(alias)),
    );
    if (!matches.length) groups.push({ adapter, versions: [adapter], aliases });
    else {
      const first = matches[0];
      first.versions.push(adapter);
      first.aliases = [...new Set([...first.aliases, ...aliases])];
      for (const extra of matches.slice(1)) {
        first.versions.push(...extra.versions);
        first.aliases = [...new Set([...first.aliases, ...extra.aliases])];
        groups.splice(groups.indexOf(extra), 1);
      }
    }
  }
  return groups;
}
