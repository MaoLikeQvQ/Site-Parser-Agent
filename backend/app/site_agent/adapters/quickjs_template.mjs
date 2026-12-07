/** 单文件站源，使用 FongMi CatVod 的 QuickJS 宿主。 */
import { Spider } from 'catvod';
import { createLibreTV, AdapterRuleError, PageFetchError, inputError, sensitiveParameter } from './libretv_core.mjs';

const SPEC = null;

async function checkUrl(value) {
  const url = new URL(value);
  const hostname = url.hostname.toLowerCase().replace(/\.$/, '');
  // 盒子宿主不暴露 DNS 校验。只接受完整域名，拒绝 IP 字面量和本地域名。
  if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password ||
      !/^(?:[a-z0-9-]+\.)+[a-z][a-z0-9-]*$/.test(hostname) ||
      /\.(?:localhost|local|internal|lan|home|arpa)$/.test(hostname)) {
    throw inputError('只支持使用公共域名的 HTTP(S) 地址。');
  }
}

export default class SiteAgentSpider extends Spider {
  source() {
    return createLibreTV(SPEC, async (url, { referer, payload }) => {
      const headers = { 'User-Agent': 'Mozilla/5.0', Referer: referer };
      const options = { headers, timeout: 25_000, callTimeout: 25_000, redirect: 0, cookie: false };
      if (payload !== undefined) {
        Object.assign(options, { method: 'POST', postType: 'json', data: payload });
      }
      const response = await this.net.req(url, options);
      if (response.error || !(response.code >= 200 && response.code < 300) ||
          typeof response.content !== 'string' || response.content.length > 4_000_000) {
        throw new PageFetchError('MQTV 查询失败或响应无效。');
      }
      return { html: response.content };
    }, checkUrl);
  }

  async searchContent(key, quick, pg = '1') {
    const page = Number(pg);
    if (page > 1) return { page, pagecount: 1, list: [] };
    const result = await this.source().search(key, page);
    return { page: 1, pagecount: 1, list: result.items.map(item => ({
      vod_id: item.url, vod_name: item.title,
    })) };
  }

  async detailContent(ids) {
    const source = this.source();
    const list = [];
    for (const id of ids) {
      const detail = await source.detail(id);
      const line = detail.lines[0];
      list.push({
        vod_id: detail.url,
        vod_name: detail.title,
        vod_play_from: line.name.replace(/[#$]/g, '·') || 'MQTV',
        vod_play_url: line.episodes.map(episode => episode.name + '$' + encodeURIComponent(episode.url)).join('#'),
      });
    }
    return { list };
  }

  async playerContent(flag, id) {
    const media = await this.source().resolve(decodeURIComponent(id));
    return { parse: 0, jx: 0, url: media.media_url, header: media.headers };
  }
}
