export class AdapterRuleError extends Error {
  constructor(message) { super(message); this.name = 'AdapterRuleError'; this.code = 'ADAPTER_RULE_ERROR'; }
}
export class PageFetchError extends Error {
  constructor(message) { super(message); this.name = 'PageFetchError'; this.code = 'PAGE_FETCH_ERROR'; }
}
export function inputError(message) { return Object.assign(new Error(message), { code: 'INVALID_INPUT' }); }
export function sensitiveParameter(name) {
  const key = name.toLowerCase().replace(/[^a-z0-9]/g, '');
  return new Set(['key', 'apikey', 'accesskey', 'authkey', 'appkey', 'token', 'accesstoken', 'refreshtoken', 'jwt', 'bearer', 'csrf', 'xsrf', 'auth', 'authorization', 'sign', 'signature', 'cookie', 'session', 'sessionid', 'phpsessid', 'password', 'secret', 'credential']).has(key)
    || /(?:token|secret|signature|apikey|accesskey|authkey)$/.test(key);
}

// 已核实的 MQTV 公开协议。通用规则依然只发送 GET。
export function createLibreTV(spec, request, checkUrl, inspectManifest) {
  const base = spec.base_url;
  if (!['http://tv.maolike.cn', 'https://tv.maolike.cn'].includes(base)) {
    throw inputError('MQTV 协议只适用于已核实的部署。');
  }

  async function query(path, payload) {
    const response = await request(base + path, { referer: base, payload, followRedirects: false });
    let data;
    try { data = JSON.parse(response.html); }
    catch { throw new AdapterRuleError('MQTV 查询接口没有返回有效 JSON。'); }
    if (!data || Array.isArray(data) || typeof data !== 'object') {
      throw new AdapterRuleError('MQTV 查询接口响应结构已变化。');
    }
    return data;
  }

  async function sources() {
    const status = await query('/api/status');
    if (status.passwordRequired !== false) throw new PageFetchError('MQTV 当前需要授权，无法使用公开查询。');
    if (!Array.isArray(status.defaultSources)) throw new AdapterRuleError('MQTV 未返回可识别的公开点播源列表。');
    const usable = new Map();
    for (const row of status.defaultSources.slice(0, 40)) {
      if (!row || row.isAdult || typeof row.key !== 'string' || !row.key || row.key.length > 100 || typeof row.name !== 'string') continue;
      const source = { key: row.key, name: row.name };
      try {
        for (const field of ['url', 'detail']) {
          const value = row[field];
          if (field === 'detail' && !value) continue;
          if (typeof value !== 'string' || Array.from(new URL(value).searchParams.keys()).some(sensitiveParameter)) {
            throw inputError('公开源地址无效');
          }
          await checkUrl(value);
          source[field] = value;
        }
      } catch { continue; }
      if (['t4', 'drpy'].includes(row.type)) source.type = row.type;
      usable.set(source.key, source);
    }
    if (!usable.size) throw new PageFetchError('MQTV 当前没有可用的公开点播源。');
    return usable;
  }

  function watch(key, id, index) {
    const params = new URLSearchParams({ source: key, id });
    if (index !== undefined) params.set('index', String(index));
    return base + '/watch?' + params;
  }

  function validId(id) { return typeof id === 'string' && /^[A-Za-z0-9_-]{1,1000}$/.test(id); }

  async function search(keyword, page) {
    keyword = keyword.trim();
    if (!keyword || keyword.length > 100 || page !== 1) {
      throw inputError('MQTV 搜索需提供 1–100 个字符，接口返回聚合列表。');
    }
    const configured = await sources();
    const data = await query('/api/search', { wd: keyword, sources: [...configured.values()], filterAdult: true });
    if (!Array.isArray(data.list)) throw new AdapterRuleError('MQTV 搜索结果结构已变化。');
    if (!data.list.length && Array.isArray(data.failures) && data.failures.length >= configured.size) {
      throw new PageFetchError('MQTV 的公开点播源暂时全部搜索失败。');
    }
    const items = [], seen = new Set();
    for (const row of data.list) {
      if (!row || !configured.has(row.sourceKey) || !validId(row.vodId) || typeof row.name !== 'string' || !row.name.trim()) continue;
      const url = watch(row.sourceKey, row.vodId);
      if (seen.has(url)) continue;
      seen.add(url);
      items.push({ title: row.name.trim(), url });
      if (items.length === 100) break;
    }
    if (data.list.length && !items.length) throw new AdapterRuleError('MQTV 的作品标识或来源字段无法识别。');
    const url = base + '/api/search';
    return { request: { method: 'POST', url }, source_url: url, page, items, empty: !items.length, transport: 'json_api' };
  }

  async function readDetail(value) {
    const url = new URL(value);
    if (url.origin !== base || url.pathname !== '/watch' || url.username || url.password) {
      throw inputError('请选择当前 MQTV 站点的作品或集数地址。');
    }
    const id = url.searchParams.get('id');
    if (!validId(id)) throw inputError('MQTV 作品标识无效。');
    const source = (await sources()).get(url.searchParams.get('source'));
    if (!source) throw new PageFetchError('这个作品的点播源当前不可用，请重新搜索。');
    const params = new URLSearchParams({ id, source: JSON.stringify(source) });
    const { videoInfo, episodes } = await query('/api/detail?' + params);
    if (!videoInfo || typeof videoInfo !== 'object' || Array.isArray(videoInfo) || !Array.isArray(episodes)) {
      throw new AdapterRuleError('MQTV 详情或剧集列表结构已变化。');
    }
    return { source, id, videoInfo, episodes, index: url.searchParams.get('index') };
  }

  async function detail(url, lineId) {
    if (lineId && lineId !== '1') throw inputError('请选择作品对应的点播线路。');
    const { source, id, videoInfo, episodes } = await readDetail(url);
    const items = episodes.flatMap((value, index) =>
      typeof value === 'string' && value.trim()
        ? [{ id: '1:' + (index + 1), name: '第' + (index + 1) + '集', url: watch(source.key, id, index), url_type: 'episode_page' }]
        : []);
    if (!items.length) throw new PageFetchError('该来源暂时没有可用剧集。');
    return { title: videoInfo.title || id, url: watch(source.key, id), selected_line_id: '1', episodes_scope: 'all',
      lines: [{ id: '1', name: source.name, episodes_loaded: true, episodes: items }] };
  }

  async function resolve(url) {
    const { source, episodes, index } = await readDetail(url);
    if (!index || !/^\d{1,8}$/.test(index) || Number(index) >= episodes.length) throw inputError('MQTV 集数标识无效。');
    let media = episodes[Number(index)];
    if (typeof media !== 'string' || !media.trim()) throw new PageFetchError('该集暂时没有可用播放地址。');
    if (['t4', 'drpy'].includes(source.type)) media = (await query('/api/play', { source, episode: media })).url;
    let kind;
    try {
      if (typeof media === 'string') {
        await checkUrl(media);
        kind = new URL(media).pathname.toLowerCase().match(/\.(m3u8|mp4|flv|mpd)$/)?.[1];
      }
    } catch (error) {
      if (error instanceof PageFetchError) throw error;
    }
    if (!kind) throw new PageFetchError('该集没有返回受支持的公共媒体地址。');
    const headers = { 'User-Agent': 'Mozilla/5.0' };
    const result = { page_url: url, source: source.key, strategy: 'libretv_api', rule_reused: true,
      resolved: true, media_url: media, media_type: kind === 'm3u8' ? 'hls' : kind, headers };
    if (!inspectManifest) return result;
    return { ...result, ...await inspectManifest(media, headers), note: '站点返回了媒体地址。仅检查 HLS 清单。' };
  }

  return { search, detail, resolve };
}
