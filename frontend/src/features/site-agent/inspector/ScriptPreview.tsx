import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { Alert, Button, Spin, Tabs } from "antd";

import { readAdapterFile } from "../api/client";
import type { Adapter, AdapterFile } from "../api/contracts";
import { adapterFiles } from "./adapter-files";

const CodePreview = lazy(() => import("./CodePreview"));

type FileResult = { key: string; content?: string; error?: string };

type ScriptPreviewProps = { adapter: Adapter };

/** 切换站点时重置整个预览会话，包括打开状态、选中文件和旧正文。 */
export default function ScriptPreview(props: ScriptPreviewProps) {
  return <AdapterScriptPreview key={props.adapter.id} {...props} />;
}

/** 文件只在打开预览后按需读取，站点或文件变化会取消旧请求。 */
function AdapterScriptPreview({ adapter }: ScriptPreviewProps) {
  const adapterId = adapter.id;
  const [openedFor, setOpenedFor] = useState("");
  const [kind, setKind] = useState<AdapterFile>("adapter.py");
  const [result, setResult] = useState<FileResult | null>(null);
  const [retry, setRetry] = useState(0);
  const sequence = useRef(0);
  const opened = openedFor === adapterId;
  const available = adapterFiles(adapter);
  const selected = available.find((file) => file.key === kind) || available[0];
  const resultKey = `${adapterId}/${selected.key}`;
  const current = result?.key === resultKey ? result : null;

  useEffect(() => {
    if (!opened) return;
    const controller = new AbortController();
    const requestId = ++sequence.current;
    setResult(null);

    async function load() {
      try {
        const content = await readAdapterFile(
          adapterId,
          selected.key,
          controller.signal,
        );
        if (selected.language === "json") {
          try {
            JSON.parse(content);
          } catch {
            throw new Error(
              "保存的文件不是有效 JSON，无法显示结构，请检查该站点文件。",
            );
          }
        }
        if (!controller.signal.aborted && requestId === sequence.current)
          setResult({ key: resultKey, content });
      } catch (error) {
        if (!controller.signal.aborted && requestId === sequence.current)
          setResult({
            key: resultKey,
            error:
              error instanceof Error ? error.message : "文件读取失败，请重试。",
          });
      }
    }

    void load();
    return () => controller.abort();
  }, [adapterId, opened, selected.key, selected.language, resultKey, retry]);

  return (
    <section className="sa-script-preview" aria-label="已保存脚本预览">
      <div className="sa-code-toolbar">
        <div className="sa-code-label">
          <h3>已保存脚本</h3>
          <p>按需查看当前站点的文件，预览不会执行脚本。</p>
        </div>
        <Button
          onClick={() => {
            if (opened) setOpenedFor("");
            else {
              setKind("adapter.py");
              setOpenedFor(adapterId);
            }
          }}
        >
          {opened ? "收起脚本" : "查看脚本"}
        </Button>
      </div>
      {opened && (
        <Tabs
          size="small"
          tabBarGutter={12}
          activeKey={selected.key}
          onChange={(key) => setKind(key as AdapterFile)}
          items={available.map((file) => ({
            key: file.key,
            label: file.label,
            children:
              file.key !== selected.key ? null : current?.error ? (
                <Alert
                  type="error"
                  title={current.error}
                  showIcon
                  action={
                    <Button
                      size="small"
                      onClick={() => setRetry((value) => value + 1)}
                    >
                      重试读取
                    </Button>
                  }
                />
              ) : current?.content !== undefined ? (
                <Suspense fallback={<div role="status">正在加载代码预览…</div>}>
                  {selected.language === "json" ? (
                    <CodePreview
                      title="文件预览"
                      value={JSON.parse(current.content)}
                      fileName={selected.key}
                    />
                  ) : (
                    <CodePreview
                      title="文件预览"
                      code={current.content}
                      language={selected.language}
                      fileName={selected.key}
                    />
                  )}
                </Suspense>
              ) : (
                <div className="sa-code-loading" role="status">
                  <Spin size="small" />
                  <span>正在读取 {selected.key}…</span>
                </div>
              ),
          }))}
        />
      )}
    </section>
  );
}
