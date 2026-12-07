import { Alert, Button, Input, Modal } from "antd";
import type { FormEvent } from "react";
import type { Config } from "../api/contracts";

type Props = {
  open: boolean;
  site: string;
  keyword: string;
  cachedReady?: boolean;
  running: boolean;
  starting: boolean;
  config: Config | null;
  error: string;
  onSiteChange: (site: string) => void;
  onKeywordChange: (keyword: string) => void;
  onClose: () => void;
  onSubmit: (event: FormEvent) => Promise<void>;
};

export function AddSiteDialog({
  open,
  site,
  keyword,
  cachedReady,
  running,
  starting,
  config,
  error,
  onSiteChange,
  onKeywordChange,
  onClose,
  onSubmit,
}: Props) {
  return (
    <Modal
      title="新增站点"
      open={open}
      onCancel={onClose}
      footer={null}
      destroyOnHidden
      width={440}
      className="sa-add-modal"
    >
      <form onSubmit={onSubmit} className="sa-add-form">
        <label htmlFor="site-url">网站地址</label>
        <Input
          id="site-url"
          type="url"
          required
          maxLength={2000}
          value={site}
          onChange={(event) => onSiteChange(event.target.value)}
          placeholder="https://example.com"
          autoComplete="url"
        />
        <label htmlFor="site-keyword">验证搜索词</label>
        <Input
          id="site-keyword"
          required
          maxLength={100}
          value={keyword}
          onChange={(event) => onKeywordChange(event.target.value)}
        />
        <p>
          {cachedReady
            ? "此站点已有有效规则，将直接搜索，不会重新解析。"
            : "首次接入会探索搜索、详情和剧集结构，验证后保存规则。"}
        </p>
        {config && !config.configured && !cachedReady && (
          <Alert
            type="info"
            title="先配置后端 AI 接口"
            description={config.message}
          />
        )}
        {error && <Alert type="error" title={error} />}
        <Button
          type="primary"
          htmlType="submit"
          block
          loading={starting}
          disabled={!cachedReady && (!config?.configured || running)}
        >
          {cachedReady ? "使用已有规则搜索" : "开始解析"}
        </Button>
      </form>
    </Modal>
  );
}
