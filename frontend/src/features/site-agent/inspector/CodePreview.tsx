import { useEffect, useId, useMemo, useState } from "react";
import { Alert, Button, Empty, Tabs } from "antd";
import CodeMirror, { EditorView, type Extension } from "@uiw/react-codemirror";
import { json } from "@codemirror/lang-json";

import "./code-preview.css";

type CodePreviewProps = {
  title: string;
  value?: unknown;
  code?: string;
  language?: "json" | "python" | "javascript";
  fileName?: string;
};

/** 结构视图只展开用户打开的层级，避免一次渲染整份站点详情。 */
function JsonNode({
  name,
  value,
  depth = 0,
}: {
  name: string;
  value: unknown;
  depth?: number;
}) {
  const [open, setOpen] = useState(depth === 0);
  const composite = value !== null && typeof value === "object";

  if (!composite) {
    const type = value === null ? "null" : typeof value;
    return (
      <div className="sa-json-leaf">
        <span className="sa-json-key">{name}</span>
        <span className="sa-json-type">{type}</span>
        <span className="sa-json-value">{JSON.stringify(value)}</span>
      </div>
    );
  }

  const array = Array.isArray(value);
  const entries = Object.entries(value as Record<string, unknown>);
  return (
    <details
      className="sa-json-node"
      open={open}
      onToggle={(event) => setOpen(event.currentTarget.open)}
    >
      <summary>
        <span className="sa-json-key">{name}</span>
        <span className="sa-json-type">{array ? "array" : "object"}</span>
        <span className="sa-json-count">
          {entries.length} {array ? "项" : "个字段"}
        </span>
      </summary>
      {open && (
        <div className="sa-json-children">
          {entries.length ? (
            entries.map(([key, child]) => (
              <JsonNode
                key={key}
                name={array ? `[${key}]` : key}
                value={child}
                depth={depth + 1}
              />
            ))
          ) : (
            <span className="sa-json-empty">
              {array ? "空数组 []" : "空对象 {}"}
            </span>
          )}
        </div>
      )}
    </details>
  );
}

/** 展示后端原始结果或已保存脚本；只读，不格式化或执行脚本文本。 */
export default function CodePreview({
  title,
  value,
  code,
  language = "json",
  fileName,
}: CodePreviewProps) {
  const id = useId();
  const [copyStatus, setCopyStatus] = useState<"idle" | "copied" | "failed">(
    "idle",
  );
  const [syntax, setSyntax] = useState<Extension>(() => json());
  const [syntaxFailed, setSyntaxFailed] = useState(false);
  const isJson = code === undefined;
  const text = useMemo(() => {
    if (code !== undefined) return code;
    if (value === undefined) return "";
    return JSON.stringify(value, null, 2);
  }, [code, value]);
  useEffect(() => {
    let current = true;
    setSyntaxFailed(false);
    if (language === "json") {
      setSyntax(json());
      return;
    }
    setSyntax([]);
    const load =
      language === "python"
        ? import("@codemirror/lang-python").then((module) => module.python())
        : import("@codemirror/lang-javascript").then((module) =>
            module.javascript(),
          );
    void load
      .then((extension) => {
        if (current) setSyntax(extension);
      })
      .catch(() => {
        if (current) setSyntaxFailed(true);
      });
    return () => {
      current = false;
    };
  }, [language]);

  const extensions = useMemo(() => {
    return [
      syntax,
      EditorView.contentAttributes.of({
        "aria-label": `${title}代码内容`,
        "aria-readonly": "true",
        role: "textbox",
        tabindex: "0",
      }),
    ];
  }, [syntax, title]);

  useEffect(() => setCopyStatus("idle"), [text]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setCopyStatus("copied");
    } catch {
      setCopyStatus("failed");
    }
  }

  const editor = (
    <div className="sa-code-editor" role="region" aria-label={`${title}代码`}>
      <CodeMirror
        value={text}
        extensions={extensions}
        editable={false}
        readOnly
        indentWithTab={false}
        theme="light"
        width="100%"
        maxHeight="420px"
        basicSetup={{
          lineNumbers: true,
          foldGutter: true,
          searchKeymap: true,
          autocompletion: false,
          highlightActiveLine: false,
          highlightActiveLineGutter: false,
        }}
      />
    </div>
  );

  return (
    <section className="sa-code-preview" aria-labelledby={id}>
      <div className="sa-code-toolbar">
        <div className="sa-code-label">
          <h3 id={id}>{title}</h3>
          {fileName && <span>{fileName}</span>}
        </div>
        <Button
          size="small"
          onClick={() => void copy()}
          disabled={code === undefined && value === undefined}
        >
          {copyStatus === "copied"
            ? "已复制"
            : isJson
              ? "复制 JSON"
              : "复制代码"}
        </Button>
      </div>
      {copyStatus === "failed" && (
        <Alert
          type="error"
          title="复制失败，请在代码区域选中内容后手动复制。"
          showIcon
        />
      )}
      {syntaxFailed && (
        <Alert
          type="warning"
          title="语法高亮加载失败，仍可查看和复制完整代码。"
          showIcon
        />
      )}
      <span className="sa-code-copy-status" role="status">
        {copyStatus === "copied" ? "已复制完整内容" : ""}
      </span>
      {code === undefined && value === undefined ? (
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description="执行操作后，在这里查看返回数据。"
        />
      ) : isJson ? (
        <Tabs
          size="small"
          defaultActiveKey="code"
          items={[
            { key: "code", label: "代码", children: editor },
            {
              key: "structure",
              label: "结构",
              children: (
                <div
                  className="sa-json-tree"
                  role="region"
                  aria-label={`${title}结构`}
                  tabIndex={0}
                >
                  <JsonNode key={text} name="$" value={value} />
                </div>
              ),
            },
          ]}
        />
      ) : (
        editor
      )}
    </section>
  );
}
