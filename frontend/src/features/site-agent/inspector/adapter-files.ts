import type { Adapter, AdapterFile } from "../api/contracts";

const files: {
  key: AdapterFile;
  label: string;
  download: string;
  language: "python" | "javascript" | "json";
  requires?: "node_script_sha256" | "quickjs_export";
}[] = [
  { key: "adapter.py", label: "Python", download: "下载 Python 函数脚本", language: "python" },
  { key: "recipe.json", label: "规则 JSON", download: "下载规则 JSON", language: "json" },
  { key: "adapter.mjs", label: "Node.js", download: "下载 Node.js 脚本", language: "javascript", requires: "node_script_sha256" },
  { key: "package.json", label: "依赖清单", download: "下载 Node.js 依赖清单", language: "json", requires: "node_script_sha256" },
  { key: "adapter.quickjs.js", label: "QuickJS", download: "下载 QuickJS 站源脚本", language: "javascript", requires: "quickjs_export" },
  { key: "quickjs.config.json", label: "订阅配置", download: "下载盒子订阅配置", language: "json", requires: "quickjs_export" },
];

export function adapterFiles(adapter: Adapter) {
  return files.filter((file) => !file.requires || adapter[file.requires]);
}
