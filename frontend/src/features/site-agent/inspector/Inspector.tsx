import { lazy, Suspense, type ReactNode } from "react";
import { Empty, Select, Tabs } from "antd";
import type { Adapter, Operation } from "../api/contracts";
import { adapterDownloads } from "./adapter-downloads";
import { DataPreview } from "./DataPreview";

const ScriptPreview = lazy(() => import("./ScriptPreview"));

export type InspectorTab = "data" | "scripts" | "logs";
export const operationLabels: Record<Operation, string> = {
  search: "搜索结果",
  detail: "作品详情",
  line: "线路集数",
  resolve: "播放信息",
};

type Props = {
  tab: InspectorTab;
  hiddenOnMobile: boolean;
  onChange: (tab: InspectorTab) => void;
  selected?: Adapter;
  operation: Operation;
  results: Partial<Record<Operation, unknown>>;
  onOperationChange: (key: Operation) => void;
  logs: ReactNode;
};

export function Inspector({
  tab,
  hiddenOnMobile,
  onChange,
  selected,
  operation,
  results,
  onOperationChange,
  logs,
}: Props) {
  const downloadItems = adapterDownloads(selected);
  const dataInspector = (
    <section className="sa-data-preview" aria-label="JSON 数据预览">
      {selected && (
        <details className="sa-validation">
          <summary>
            验证范围 · {selected.validation.detail_count} 个作品详情
          </summary>
          <p>{selected.validation.scope}</p>
          {selected.validation.warnings.map((warning, index) => (
            <p className="sa-validation-warning" key={index}>
              {warning}
            </p>
          ))}
        </details>
      )}
      <Select
        aria-label="数据类型"
        value={operation}
        onChange={(key) => onOperationChange(key)}
        options={Object.entries(operationLabels).map(([value, label]) => ({
          value,
          label,
        }))}
      />
      <DataPreview
        title={`${operationLabels[operation]} JSON`}
        value={results[operation]}
        fileName={`${operation}.json`}
      />
    </section>
  );

  return (
    <aside
      className={`sa-inspector ${hiddenOnMobile ? "is-mobile-hidden" : ""}`}
      aria-label="检查器"
    >
      <Tabs
        activeKey={tab}
        onChange={(key) => onChange(key as InspectorTab)}
        items={[
          { key: "data", label: "数据", children: dataInspector },
          {
            key: "scripts",
            label: "脚本",
            children: selected ? (
              <>
                <div className="sa-inspector-heading">
                  <strong>{selected.spec.name}</strong>
                  <span>已保存文件 · 只读</span>
                </div>
                <Suspense fallback={<p role="status">正在加载脚本面板…</p>}>
                  <ScriptPreview adapter={selected} />
                </Suspense>
                <div className="sa-file-downloads">
                  {downloadItems.map((item) => (
                    <div key={item.key}>{item.label}</div>
                  ))}
                </div>
              </>
            ) : (
              <Empty
                image={Empty.PRESENTED_IMAGE_SIMPLE}
                description="选择站点后查看脚本"
              />
            ),
          },
          { key: "logs", label: "任务日志", children: logs },
        ]}
      />
    </aside>
  );
}
