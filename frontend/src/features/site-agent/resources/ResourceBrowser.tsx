import { Alert, Button, Dropdown, Empty, Input } from "antd";
import type { FormEvent } from "react";
import type { Adapter, Detail, Media, SearchItem } from "../api/contracts";
import { adapterDownloads } from "../inspector/adapter-downloads";

type Props = {
  hiddenOnMobile: boolean;
  selected?: Adapter;
  pendingSite: string;
  query: string;
  items: SearchItem[];
  searched: boolean;
  detail: Detail | null;
  lineIndex: number;
  episode: string;
  media: Media | null;
  busy: string;
  error: string;
  copied: boolean;
  searchTransport?: { transport?: string; api_fallback?: string };
  onAdd: () => void;
  onSearch: (event: FormEvent) => void;
  onQueryChange: (query: string) => void;
  onClearError: () => void;
  onSelectWork: (url: string) => void;
  onSelectLine: (index: number) => void;
  onSelectEpisode: (url: string) => void;
  onCopyMedia: (url: string) => Promise<void>;
  onInspectMedia: () => void;
};

export function ResourceBrowser({
  hiddenOnMobile,
  selected,
  pendingSite,
  query,
  items,
  searched,
  detail,
  lineIndex,
  episode,
  media,
  busy,
  error,
  copied,
  searchTransport,
  onAdd,
  onSearch,
  onQueryChange,
  onClearError,
  onSelectWork,
  onSelectLine,
  onSelectEpisode,
  onCopyMedia,
  onInspectMedia,
}: Props) {
  const downloadItems = adapterDownloads(selected);
  const mediaUrl = media?.media_url;

  return (
    <main
      className={`sa-workspace ${hiddenOnMobile ? "is-mobile-hidden" : ""}`}
      aria-label="资源浏览"
    >
      <div className="sa-workspace-toolbar">
        <form className="sa-search" onSubmit={onSearch}>
          <Input
            aria-label="搜索作品"
            placeholder={
              selected
                ? `在 ${selected.spec.name} 中搜索`
                : "先选择或添加一个站点"
            }
            value={query}
            required
            maxLength={100}
            onChange={(event) => onQueryChange(event.target.value)}
            disabled={!selected}
            allowClear
          />
          <Button
            htmlType="submit"
            type="primary"
            loading={busy === "正在搜索作品"}
            disabled={!selected || !!busy}
          >
            搜索
          </Button>
        </form>
        {selected && (
          <Dropdown menu={{ items: downloadItems }} trigger={["click"]}>
            <Button aria-label="下载站点文件">下载 ▾</Button>
          </Dropdown>
        )}
      </div>
      <div className="sa-resource-scroll">
        {searchTransport?.transport && (
          <div className="sa-result-source" role="status">
            {searchTransport.transport === "json_api"
              ? "公开 API"
              : "网页解析"}
            {searchTransport.api_fallback && (
              <span> · 接口不可用，已使用网页</span>
            )}
          </div>
        )}
        {error && (
          <Alert
            closable
            onClose={onClearError}
            type="error"
            title={error}
            showIcon
            className="sa-feedback"
          />
        )}
        {!selected && (
          <div className="sa-workspace-empty">
            <span className="sa-empty-glyph">⌘</span>
            <h2>{pendingSite ? "正在接入网站" : "选择一个站点开始搜索"}</h2>
            <p>
              {pendingSite
                ? "下方显示实际解析阶段，结果会在验证完成后显示。"
                : "添加网站，保存规则后即可直接搜索和选集。"}
            </p>
            {!pendingSite && (
              <Button type="primary" onClick={onAdd}>
                新增站点
              </Button>
            )}
          </div>
        )}
        {selected && !searched && (
          <div className="sa-workspace-empty">
            <span className="sa-empty-glyph">⌕</span>
            <h2>搜索作品</h2>
            <p>使用已保存的站点规则，无需再次调用 AI。</p>
            <small>{selected.spec.base_url}</small>
          </div>
        )}
        {selected && searched && (
          <div
            className={`sa-resource-columns ${detail ? "has-detail" : ""}`}
          >
            <section className="sa-results" aria-label="搜索结果列表">
              <div className="sa-section-heading">
                <h2>搜索结果</h2>
                <span>{items.length} 部作品</span>
              </div>
              {!items.length && (
                <Empty
                  image={Empty.PRESENTED_IMAGE_SIMPLE}
                  description="没有找到作品，试试其他关键词"
                />
              )}
              {items.map((item) => (
                <Button
                  type="text"
                  className={`sa-result ${detail?.url === item.url ? "is-selected" : ""}`}
                  key={item.url}
                  disabled={!!busy}
                  onClick={() => onSelectWork(item.url)}
                >
                  <span className="sa-result-icon">▤</span>
                  <span>{item.title}</span>
                  <small>查看选集 →</small>
                </Button>
              ))}
            </section>
            {detail && (
              <section className="sa-detail" aria-label="作品选集">
                <div className="sa-section-heading">
                  <h2>{detail.title}</h2>
                  <span>{detail.lines.length} 条线路</span>
                </div>
                <div role="group" aria-label="播放线路" className="sa-lines">
                  {detail.lines.map((line, index) => (
                    <Button
                      key={line.id || index}
                      size="small"
                      type={lineIndex === index ? "primary" : "default"}
                      aria-pressed={lineIndex === index}
                      disabled={!!busy}
                      onClick={() => onSelectLine(index)}
                    >
                      {line.name}
                      <small>
                        {line.episodes_loaded === false
                          ? "待加载"
                          : `${line.episodes.length} 集`}
                      </small>
                    </Button>
                  ))}
                </div>
                <div className="sa-episodes">
                  {detail.lines[lineIndex]?.episodes.map((item) => (
                    <Button
                      key={item.url}
                      type={episode === item.url ? "primary" : "default"}
                      disabled={!!busy}
                      onClick={() => onSelectEpisode(item.url)}
                    >
                      {item.name}
                    </Button>
                  ))}
                </div>
                {detail.lines[lineIndex]?.episodes_loaded === false &&
                  !busy && (
                    <Button
                      type="link"
                      onClick={() => onSelectLine(lineIndex)}
                    >
                      重试加载所选线路
                    </Button>
                  )}
                {media && (
                  <section className="sa-media" aria-label="播放解析结果">
                    <h3>
                      {media.resolved
                        ? "已解析本集真实播放地址"
                        : "尚未取得已验证的媒体"}
                    </h3>
                    <p>
                      {media.rule_reused
                        ? `已复用固定播放规则 · ${media.source || "默认来源"}`
                        : "浏览器嗅探"}
                    </p>
                    <p>
                      清单{" "}
                      {media.manifest_verified || media.verified
                        ? "已验证"
                        : "未验证"}{" "}
                      · 视频解码{" "}
                      {media.playback_verified ? "已观察到" : "未验证"}
                    </p>
                    {mediaUrl && (
                      <>
                        <a
                          className="sa-media-url"
                          href={mediaUrl}
                          target="_blank"
                          rel="noreferrer"
                        >
                          {mediaUrl}
                        </a>
                        <div className="sa-media-actions">
                          <Button
                            size="small"
                            onClick={() => onCopyMedia(mediaUrl)}
                          >
                            {copied ? "已复制" : "复制播放地址"}
                          </Button>
                          <Button size="small" onClick={onInspectMedia}>
                            查看播放 JSON
                          </Button>
                        </div>
                      </>
                    )}
                    {media.verification_error && (
                      <Alert
                        type="warning"
                        title={media.verification_error}
                      />
                    )}
                  </section>
                )}
              </section>
            )}
          </div>
        )}
      </div>
    </main>
  );
}
