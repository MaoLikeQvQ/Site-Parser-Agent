import { Button } from "antd";
import type { SiteGroup } from "./site-group";

type Props = {
  groups: SiteGroup[];
  selectedId?: string;
  onSelect: (group: SiteGroup) => void;
  onAdd: () => void;
};

export function SiteNavigation({ groups, selectedId, onSelect, onAdd }: Props) {
  return (
    <nav aria-label="站点列表" className="sa-site-navigation">
      <div className="sa-nav-heading">
        <h2>站点</h2>
        <span>{groups.length}</span>
      </div>
      <Button
        className="sa-add-site"
        block
        onClick={onAdd}
      >
        ＋ 新增站点
      </Button>
      <div className="sa-sites">
        {groups.map((group) => (
          <Button
            type="text"
            key={group.adapter.id}
            aria-pressed={selectedId === group.adapter.id}
            className={`sa-site-row ${selectedId === group.adapter.id ? "is-selected" : ""}`}
            onClick={() => onSelect(group)}
          >
            <span
              className={`sa-site-dot ${group.adapter.status === "stale" ? "is-stale" : ""}`}
            />
            <span className="sa-site-copy">
              <strong>{group.adapter.spec.name}</strong>
              <small>{new URL(group.adapter.spec.base_url).host}</small>
            </span>
            <span className="sa-site-version">
              {group.adapter.status === "stale" ? "待修复" : "已保存"}
            </span>
          </Button>
        ))}
        {!groups.length && (
          <p className="sa-nav-empty">添加网站后，已验证的规则会保存在这里。</p>
        )}
      </div>
      <div className="sa-nav-footer">
        规则保存在本地
        <br />
        已有站点直接复用
      </div>
    </nav>
  );
}
