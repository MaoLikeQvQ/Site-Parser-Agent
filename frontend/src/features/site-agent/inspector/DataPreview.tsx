import { lazy, Suspense } from "react";
import { Empty } from "antd";

const CodePreview = lazy(() => import("./CodePreview"));

export function DataPreview({
  title,
  value,
  fileName,
}: {
  title: string;
  value: unknown;
  fileName?: string;
}) {
  return value === undefined ? (
    <Empty
      image={Empty.PRESENTED_IMAGE_SIMPLE}
      description="执行操作后查看返回数据"
    />
  ) : (
    <Suspense fallback={<p role="status">正在加载预览…</p>}>
      <CodePreview title={title} value={value} fileName={fileName} />
    </Suspense>
  );
}
