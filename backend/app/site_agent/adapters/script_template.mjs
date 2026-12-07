/**
 * 可独立运行的 Node.js 站点脚本。安装依赖：npm install cheerio@1.2.0
 * search 只返回列表；detail/line 按需获取集数；resolve 只解析指定一集。
 * 不依赖 Python、AI Key 或本地 API，不执行网页中的 JavaScript。
 */
import { load } from 'cheerio';
import { createHash, createDecipheriv } from 'node:crypto';
import { lookup } from 'node:dns/promises';
import { BlockList, isIP } from 'node:net';
import { realpathSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';
import { createLibreTV, AdapterRuleError, PageFetchError, inputError, sensitiveParameter } from './libretv_core.mjs';

export const SPEC = null; // 保存时嵌入已验证的站点规则，不含 API Key。

export { AdapterRuleError, PageFetchError };
class SearchApiUnavailable extends Error {}

function jsonPath(value, path) {
  for (const part of path ? path.split('.') : []) {
    if (!/^(?:[A-Za-z_][A-Za-z0-9_]*|[0-9]+)$/.test(part) || ['__proto__', 'prototype', 'constructor'].includes(part)) {
      throw inputError('JSON 字段路径只支持普通字段名和数字下标。');
    }
    if (value === null || typeof value !== 'object' || !Object.hasOwn(value, part)) {
      throw new SearchApiUnavailable('接口字段不匹配。');
    }
    value = value[part];
  }
  return value;
}

// 公共地址检查与 Python 版一致：逐跳检查重定向，拒绝本机、内网和保留地址。
const blocked = new BlockList();
for (const [network, prefix] of [
  ['0.0.0.0', 8], ['10.0.0.0', 8], ['100.64.0.0', 10], ['127.0.0.0', 8],
  ['169.254.0.0', 16], ['172.16.0.0', 12], ['192.0.0.0', 24], ['192.0.2.0', 24],
  ['192.168.0.0', 16], ['198.18.0.0', 15], ['198.51.100.0', 24], ['203.0.113.0', 24],
  ['224.0.0.0', 4], ['240.0.0.0', 4],
]) blocked.addSubnet(network, prefix, 'ipv4');
for (const [network, prefix] of [['2001::', 23], ['2001:db8::', 32], ['2002::', 16], ['3fff::', 20]]) {
  blocked.addSubnet(network, prefix, 'ipv6');
}
const ipv6Global = new BlockList();
ipv6Global.addSubnet('2000::', 3, 'ipv6');
function isPublicIP(address) {
  if (isIP(address) === 4) return !blocked.check(address, 'ipv4');
  return isIP(address) === 6 && ipv6Global.check(address, 'ipv6') && !blocked.check(address, 'ipv6');
}
export async function publicUrl(value) {
  let url;
  try { url = new URL(value); } catch { throw inputError('必须是有效的公共 HTTP(S) 地址。'); }
  if (String(value).length > 6000 || !['http:', 'https:'].includes(url.protocol) || url.username || url.password) {
    throw inputError('只允许无内嵌凭据的公共 HTTP(S) 地址。');
  }
  const hostname = url.hostname.replace(/^\[|\]$/g, '');
  let addresses;
  try { addresses = await lookup(hostname, { all: true }); }
  catch { throw new PageFetchError('网站域名暂时无法解析，请检查网络后重试。'); }
  if (!addresses.length || addresses.some(({ address }) => !isPublicIP(address))) {
    throw inputError('禁止访问本机、内网、链路本地或保留地址。');
  }
  return url.href;
}

/** 普通 HTTP 文本传输。最多 6 次请求、单次 25 秒、文本上限 4 MB。 */
export async function fetchPage(value, { headers = {}, referer = '', fetchImpl = fetch, checkUrl = publicUrl, payload, followRedirects = true } = {}) {
  let current = value;
  for (let hop = 0; hop < 6; hop++) {
    await checkUrl(current);
    let response;
    try {
      response = await fetchImpl(current, {
        method: payload === undefined ? 'GET' : 'POST', redirect: 'manual', signal: AbortSignal.timeout(25_000),
        headers: { 'User-Agent': 'Mozilla/5.0', ...(referer ? { Referer: referer } : {}),
          ...(payload === undefined ? {} : { 'Content-Type': 'application/json' }), ...headers },
        ...(payload === undefined ? {} : { body: JSON.stringify(payload) }),
      });
      if ([301, 302, 303, 307, 308].includes(response.status)) {
        await response.body?.cancel();
        if (!followRedirects) throw new PageFetchError('站点查询接口发生重定向。');
        const location = response.headers.get('location');
        if (!location) throw new PageFetchError('网站重定向未提供目标地址。');
        current = new URL(location, current).href;
        continue;
      }
      if (!response.ok) {
        await response.body?.cancel();
        throw new PageFetchError(`网站 HTTP 请求返回 ${response.status}。`);
      }
      const chunks = [];
      let size = 0;
      if (response.body) {
        const reader = response.body.getReader();
        while (true) {
          const { value: chunk, done } = await reader.read();
          if (done) break;
          size += chunk.byteLength;
          if (size > 4_000_000) {
            await reader.cancel();
            throw new PageFetchError('网站文本响应超过 4 MB 限制。');
          }
          chunks.push(Buffer.from(chunk));
        }
      }
      const charset = response.headers.get('content-type')?.match(/charset\s*=\s*["']?([^\s;"']+)/i)?.[1] || 'utf-8';
      return { url: current, html: new TextDecoder(charset).decode(Buffer.concat(chunks)) };
    } catch (error) {
      if (error instanceof PageFetchError) throw error;
      throw new PageFetchError('网站 HTTP 请求失败或超时，请检查网络后重试。');
    }
  }
  throw new PageFetchError('网站重定向次数超过限制。');
}

const text = node => node.text().replace(/\s+/gu, ' ').trim();
// 与 Python quote(..., safe="") 一致，防止 token 中的 +、/、= 被当成查询语法。
const encode = value => encodeURIComponent(value).replace(/[!'()*]/g, ch => `%${ch.charCodeAt(0).toString(16).toUpperCase()}`);

/** 从赋值位置读取一个严格 JSON 对象。只识别括号/字符串边界，不执行代码。 */
function jsonObjectAt(source, start) {
  let depth = 0, quoted = false, escaped = false;
  for (let i = start; i < source.length; i++) {
    const ch = source[i];
    if (quoted) {
      if (escaped) escaped = false;
      else if (ch === '\\') escaped = true;
      else if (ch === '"') quoted = false;
    } else if (ch === '"') quoted = true;
    else if (ch === '{') depth++;
    else if (ch === '}' && --depth === 0) return JSON.parse(source.slice(start, i + 1));
  }
  throw new Error('JSON 对象没有结束。');
}

export function playlistInfo(body) {
  const lines = body.replace(/^\uFEFF/, '').split(/\r?\n/);
  if (lines[0]?.trim() !== '#EXTM3U') return null;
  let duration = 0, segments = 0;
  for (const item of lines) {
    if (!item.startsWith('#EXTINF:')) continue;
    const seconds = Number(item.slice(8).split(',')[0]);
    if (!Number.isFinite(seconds) || seconds < 0) return null;
    duration += seconds; segments++;
  }
  return { duration_seconds: Math.round(duration * 1000) / 1000, master: body.includes('#EXT-X-STREAM-INF'),
    segments, endlist: body.includes('#EXT-X-ENDLIST'), encrypted: body.includes('#EXT-X-KEY') };
}

export function createSiteScript(spec = SPEC, { fetchPage: request = fetchPage, checkUrl = publicUrl } = {}) {
  if (!spec) throw inputError('脚本未嵌入站点规则。');
  const libre = spec.protocol === 'libretv'
    ? createLibreTV(spec, request, checkUrl, inspectManifest) : null;
  function scoped(value) {
    const url = new URL(value, spec.base_url);
    if (url.host !== new URL(spec.base_url).host || url.username || url.password || !['https:', 'http:'].includes(url.protocol)) {
      throw inputError('详情和剧集地址必须属于该适配器站点。');
    }
    return url.href;
  }
  async function page(value) {
    // 当前独立脚本明确支持 HTTP；浏览器专用站点不擅自换成 HTTP 或伪装解析成功。
    if (spec.page_transport !== 'http') {
      throw Object.assign(new Error('此站点需要浏览器，当前 Node.js 导出仅支持已验证的 HTTP 规则。'), { code: 'UNSUPPORTED_TRANSPORT' });
    }
    return request(value, { referer: spec.base_url });
  }
  function buildSearchRequest(keyword, pageNumber = 1) {
    if (typeof keyword !== 'string' || !keyword.trim()) throw inputError('请输入搜索关键词。');
    if (!Number.isInteger(pageNumber) || pageNumber < 1 || pageNumber > 100) throw inputError('页码必须在 1–100 之间。');
    return { method: 'GET', url: spec.search_url.replaceAll('{query}', encode(keyword)).replaceAll('{page}', String(pageNumber)) };
  }
  function parseSearchResults(html, sourceUrl, pageNumber = 1) {
    const $ = load(html), nodes = $(spec.search_item).toArray(), seen = new Set(), items = [];
    if (!nodes.length && (!spec.search_empty || !$(spec.search_empty).length)) {
      throw new AdapterRuleError('搜索未匹配结果或明确的无结果标记，请检查页面结构。');
    }
    for (const node of nodes.slice(0, 100)) {
      const item = $(node), titleNode = spec.search_title ? item.find(spec.search_title).first() : item;
      const link = spec.search_link ? item.find(spec.search_link).first() : item;
      if (!text(titleNode) || !link.attr('href')) throw new AdapterRuleError('搜索结果标题或详情地址缺失。');
      let url;
      try { url = scoped(new URL(link.attr('href'), sourceUrl)); }
      catch { throw new AdapterRuleError('搜索结果地址超出站点，可能发生域名迁移。'); }
      if (!seen.has(url)) { items.push({ title: text(titleNode), url }); seen.add(url); }
    }
    return { items, page: pageNumber, source_url: sourceUrl, empty: !items.length };
  }
  async function search(keyword, { page: pageNumber = 1 } = {}) {
    if (libre) return libre.search(keyword, pageNumber);
    const req = buildSearchRequest(keyword, pageNumber);
    let fallback = null;
    if (spec.search_api) {
      try { return await searchApi(keyword, pageNumber, spec.search_api); }
      catch (error) {
        if (!(error instanceof SearchApiUnavailable) && !(error instanceof PageFetchError)) throw error;
        fallback = '公开搜索接口不可用，已回退网页解析。';
      }
    }
    const response = await page(req.url);
    return { request: req, ...parseSearchResults(response.html, response.url, pageNumber),
      ...(fallback ? { transport: 'html', api_fallback: fallback } : {}) };
  }
  async function searchApi(keyword, pageNumber, rule) {
    const parsed = new URL(rule.url);
    if (!['http:', 'https:'].includes(parsed.protocol) || parsed.username || parsed.password || parsed.hash
        || !rule.url.includes('{query}') || [...parsed.searchParams.entries()].some(([key, value]) => sensitiveParameter(key) && !(key.toLowerCase() === 'key' && value === '{query}'))
        || [...rule.url.matchAll(/\{([^{}]*)\}/g)].some(match => !['query', 'page'].includes(match[1]))) {
      throw inputError('搜索接口必须使用无鉴权参数的 HTTP(S) 地址。');
    }
    const url = rule.url.replaceAll('{query}', encode(keyword)).replaceAll('{page}', String(pageNumber));
    const response = await page(url);
    let data;
    try { data = JSON.parse(response.html); }
    catch { throw new SearchApiUnavailable('接口未返回 JSON。'); }
    const rows = jsonPath(data, rule.items_path || '');
    if (!Array.isArray(rows)) throw new SearchApiUnavailable('接口结果不是列表。');
    const items = [], seen = new Set();
    for (const row of rows.slice(0, 100)) {
      const title = jsonPath(row, rule.title_path), target = jsonPath(row, rule.url_path);
      if (typeof title !== 'string' || !title.trim() || typeof target !== 'string' || !target.trim()) {
        throw new SearchApiUnavailable('接口作品标题或详情地址缺失。');
      }
      let href;
      try { href = scoped(target); }
      catch { throw new SearchApiUnavailable('接口详情地址超出站点。'); }
      if (!seen.has(href)) { items.push({ title: title.trim(), url: href }); seen.add(href); }
    }
    return { request: { method: 'GET', url }, items, page: pageNumber, source_url: response.url,
      empty: !items.length, transport: 'json_api' };
  }
  function parseEpisodes(html, sourceUrl, lineId) {
    const $ = load(html), episodes = [];
    for (const node of $(spec.episode_links).toArray()) {
      const link = $(node), name = text(link);
      if (!link.attr('href') || !name) throw new AdapterRuleError(`线路 ${lineId} 的集数名称或地址缺失。`);
      let url;
      try { url = scoped(new URL(link.attr('href'), sourceUrl)); }
      catch { throw new AdapterRuleError(`线路 ${lineId} 的集数地址超出站点。`); }
      episodes.push({ id: `${lineId}:${episodes.length + 1}`, name, url, url_type: 'episode_page' });
    }
    if (!episodes.length) throw new AdapterRuleError(`线路 ${lineId} 没有解析出剧集。`);
    return episodes;
  }
  function parseLines(html, sourceUrl) {
    const $ = load(html), names = $(spec.line_names).toArray(), groups = $(spec.episode_groups).toArray();
    const linked = spec.line_url_selector != null;
    if (!names.length || (groups.length && names.length !== groups.length) || (!linked && names.length !== groups.length)) {
      throw new AdapterRuleError('线路名称与剧集容器数量不一致。');
    }
    return { lines: names.map((node, index) => {
      const nameNode = $(node), name = text(nameNode), id = String(index + 1), group = groups[index] ? $(groups[index]) : null;
      if (!name) throw new AdapterRuleError('线路名称为空。');
      if (group?.find(spec.episode_links).length) {
        return { id, name, episodes_loaded: true, episodes: parseEpisodes($.html(group), sourceUrl, id) };
      }
      if (!linked) throw new AdapterRuleError(`线路 ${id} 没有解析出剧集。`);
      const link = spec.line_url_selector ? nameNode.find(spec.line_url_selector).first() : nameNode;
      if (!link.attr('href')) throw new AdapterRuleError(`线路 ${id} 缺少集数页面地址。`);
      let url;
      try { url = scoped(new URL(link.attr('href'), sourceUrl)); }
      catch { throw new AdapterRuleError('线路页面地址超出站点。'); }
      return { id, name, source_url: url, episodes_loaded: false, episodes: [] };
    }) };
  }
  function parseDetail(html, sourceUrl) {
    const $ = load(html), title = text($(spec.detail_title).first());
    if (!title) throw new AdapterRuleError('详情标题缺失。');
    return { title, url: sourceUrl, ...parseLines(html, sourceUrl) };
  }
  async function detail(url, { lineId = '' } = {}) {
    if (libre) return libre.detail(url, lineId);
    const response = await page(scoped(url)), result = parseDetail(response.html, response.url);
    const selectedId = lineId || result.lines[0].id, selected = result.lines.find(item => item.id === selectedId);
    if (!selected) throw inputError('所选线路不存在。');
    if (!selected.episodes_loaded) {
      const linePage = await page(selected.source_url), $ = load(linePage.html), groups = $(spec.episode_groups);
      if (groups.length !== 1) throw new AdapterRuleError('独立线路页必须匹配唯一剧集容器。');
      selected.episodes = parseEpisodes($.html(groups), linePage.url, selectedId);
      selected.episodes_loaded = true;
    }
    return { ...result, selected_line_id: selectedId, episodes_scope: result.lines.every(item => item.episodes_loaded) ? 'all' : 'selected' };
  }
  async function line(url, lineId) {
    if (!lineId) throw inputError('读取线路需要 lineId。');
    const result = await detail(url, { lineId });
    return { detail_url: result.url, line: result.lines.find(item => item.id === lineId) };
  }
  function parsePlayerConfig(html) {
    const variable = (spec.player_variable || 'player_aaaa').replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const match = new RegExp(`(?:var|let|const)\\s+${variable}\\s*=\\s*`).exec(html);
    try {
      if (!match) throw new Error();
      const config = jsonObjectAt(html, match.index + match[0].length);
      if (typeof config.url !== 'string' || !config.url) throw new Error();
      let token = config.url;
      const encryption = Number(config.encrypt ?? 0);
      if (encryption === 2) {
        if (!/^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/.test(token)) throw new Error();
        token = new TextDecoder('utf-8', { fatal: true }).decode(Buffer.from(token, 'base64'));
      }
      // 对应 MacCMS 的 JS unescape：%XX 按单字节读取，%uXXXX 按 UTF-16 读取。
      if ([1, 2].includes(encryption)) token = token.replace(/%u([\da-f]{4})|%([\da-f]{2})/gi, (_, wide, byte) => String.fromCharCode(parseInt(wide || byte, 16)));
      else if (encryption !== 0) throw new Error();
      return { source: String(config.from ?? ''), token, resource_id: String(config.id ?? ''), source_id: String(config.sid ?? ''), episode_number: String(config.nid ?? '') };
    } catch { throw new AdapterRuleError('本集播放器 JSON 参数缺失或编码结构改变。'); }
  }
  function buildPlaybackRequest(player) {
    const rules = spec.playback_rules || {};
    const rule = Object.hasOwn(rules, player.source) ? rules[player.source] : Object.hasOwn(rules, '*') ? rules['*'] : null;
    if (!rule) throw new AdapterRuleError(`播放器来源 ${player.source} 尚无可复用播放规则。`);
    return { mode: rule.mode, url: rule.mode === 'lucky_aes' ? rule.parser_url.replaceAll('{url}', encode(player.token)) : player.token, rule };
  }
  function parsePlaybackResponse(html, rule) {
    try {
      const $ = load(html), values = $('meta[name="viewport"]').attr('id').replace(/^now_/, '');
      const order = $('meta[charset="UTF-8"]').attr('id').replace(/^now_/, '');
      if (!/^\d+$/.test(order) || order.length !== values.length || new Set(order).size !== order.length) throw new Error();
      const seed = [...order].map((id, index) => ({ id, value: values[index] })).sort((a, b) => Number(a.id) - Number(b.id)).map(item => item.value).join('');
      const digest = createHash('md5').update(seed + (rule.key_salt ?? 'lemon')).digest('hex');
      const match = /\bvar\s+config\s*=\s*\{\s*"theme"\s*:\s*"[^"\r\n]*"\s*,\s*"url"\s*:\s*("(?:[^"\\]|\\.)*")/.exec(html);
      if (!match) throw new Error();
      const decipher = createDecipheriv('aes-128-cbc', Buffer.from(digest.slice(16)), Buffer.from(digest.slice(0, 16)));
      const decoded = Buffer.concat([decipher.update(Buffer.from(JSON.parse(match[1]), 'base64')), decipher.final()]);
      return new TextDecoder('utf-8', { fatal: true }).decode(decoded);
    } catch { throw new AdapterRuleError('播放器页面结构或 AES 解码规则已改变，需要修订播放规则。'); }
  }
  async function inspectManifest(url, headers) {
    const result = { manifests: [], manifest_verified: false, segment_verified: false, playback_verified: false, verified: false, duration_seconds: null, verification_error: null };
    if (!new URL(url).pathname.toLowerCase().endsWith('.m3u8')) return result;
    try {
      let current = url;
      for (let depth = 0; depth < 2; depth++) {
        const response = await request(current, { headers }), info = playlistInfo(response.html);
        if (!info) throw new PageFetchError('媒体服务器没有返回有效 HLS 清单。');
        result.manifests.push({ url: response.url, headers, ...info });
        if (!info.master) {
          result.manifest_verified = info.segments > 0;
          result.duration_seconds = info.duration_seconds;
          break;
        }
        const children = response.html.split(/\r?\n/).map(item => item.trim()).filter(item => item && !item.startsWith('#'));
        if (depth === 0 && children.length) current = new URL(children[0], response.url).href;
        else throw new PageFetchError('主清单没有可验证的子媒体清单。');
      }
    } catch (error) {
      if (!(error instanceof PageFetchError) && error.code !== 'INVALID_INPUT') throw error;
      result.verification_error = error.message;
    }
    return result;
  }
  async function resolve(url) {
    if (libre) return libre.resolve(url);
    if (!Object.keys(spec.playback_rules || {}).length) {
      throw new AdapterRuleError('该站点尚未保存固定播放规则，Node.js 独立脚本不执行浏览器嗅探。');
    }
    const episode = await page(scoped(url)), player = parsePlayerConfig(episode.html), req = buildPlaybackRequest(player);
    let mediaUrl = req.url, parserUrl = null;
    if (req.mode === 'lucky_aes') {
      const parser = await page(req.url);
      parserUrl = parser.url; mediaUrl = parsePlaybackResponse(parser.html, req.rule);
    }
    let mediaType;
    try {
      await checkUrl(mediaUrl);
      const extension = new URL(mediaUrl).pathname.toLowerCase().match(/\.(m3u8|mp4|flv|mpd)$/)?.[1];
      if (!extension) throw new Error();
      mediaType = extension === 'm3u8' ? 'hls' : extension;
    } catch (error) {
      if (error instanceof PageFetchError) throw error;
      throw new AdapterRuleError('解析结果不是支持的公共 HTTP(S) 媒体地址，不能返回播放器页面或加密令牌。');
    }
    const headers = { 'User-Agent': 'Mozilla/5.0' };
    const policy = req.rule.media_referer || 'none';
    if (policy !== 'none') headers.Referer = policy === 'parser' && parserUrl ? parserUrl : episode.url;
    return { page_url: episode.url, source: player.source, resource_id: player.resource_id, source_id: player.source_id,
      episode_number: player.episode_number, strategy: req.mode, rule_reused: true, parser_url: parserUrl,
      resolved: true, media_url: mediaUrl, media_type: mediaType, headers, ...await inspectManifest(mediaUrl, headers),
      note: '已按保存规则解析本集地址；仅检查清单，不下载分片或验证视频解码、整集完整性。' };
  }
  async function workflow(keyword, { page: pageNumber = 1, resultIndex = 0, onStep } = {}) {
    const searchResult = await search(keyword, { page: pageNumber });
    onStep?.({ stage: 'search', result: searchResult });
    let selected = null, detailResult = null;
    if (searchResult.items.length) {
      if (!Number.isInteger(resultIndex) || resultIndex < 0 || resultIndex >= searchResult.items.length) throw inputError('所选搜索结果序号超出范围。');
      selected = searchResult.items[resultIndex]; detailResult = await detail(selected.url);
      onStep?.({ stage: 'detail', result: detailResult }); onStep?.({ stage: 'lines', result: { lines: detailResult.lines } });
    }
    return { schema_version: 2, site_url: spec.base_url, keyword, search: searchResult, selected_result: selected, detail: detailResult, address_type: 'episode_page' };
  }
  async function execute({ operation, keyword = '', url = '', page: pageNumber = 1, result_index: resultIndex = 0, line_id: lineId = '' }, { onStep } = {}) {
    if (operation === 'workflow') return workflow(keyword, { page: pageNumber, resultIndex, onStep });
    let result;
    if (operation === 'search') result = await search(keyword, { page: pageNumber });
    else if (operation === 'detail') result = await detail(url, { lineId });
    else if (operation === 'line') result = await line(url, lineId);
    else if (operation === 'resolve') result = await resolve(url);
    else throw inputError('未知适配器操作。');
    onStep?.({ stage: operation, result }); return result;
  }
  return { buildSearchRequest, parseSearchResults, search, parseEpisodes, parseLines, parseDetail, detail, line,
    parsePlayerConfig, buildPlaybackRequest, parsePlaybackResponse, resolve, workflow, execute };
}

// 既支持模块 import，也支持命令行。导入时不会联网或自动运行。
export const buildSearchRequest = (...args) => createSiteScript().buildSearchRequest(...args);
export const parseSearchResults = (...args) => createSiteScript().parseSearchResults(...args);
export const search = (...args) => createSiteScript().search(...args);
export const parseEpisodes = (...args) => createSiteScript().parseEpisodes(...args);
export const parseLines = (...args) => createSiteScript().parseLines(...args);
export const parseDetail = (...args) => createSiteScript().parseDetail(...args);
export const detail = (...args) => createSiteScript().detail(...args);
export const line = (...args) => createSiteScript().line(...args);
export const parsePlayerConfig = (...args) => createSiteScript().parsePlayerConfig(...args);
export const buildPlaybackRequest = (...args) => createSiteScript().buildPlaybackRequest(...args);
export const parsePlaybackResponse = (...args) => createSiteScript().parsePlaybackResponse(...args);
export const resolve = (...args) => createSiteScript().resolve(...args);
export const workflow = (...args) => createSiteScript().workflow(...args);
export const execute = (...args) => createSiteScript().execute(...args);

// macOS 的 /var 与 /private/var、符号链接可能指向同一文件，先统一真实路径。
if (process.argv[1] && realpathSync(fileURLToPath(import.meta.url)) === realpathSync(process.argv[1])) {
  try {
    const { positionals, values } = parseArgs({ allowPositionals: true, options: {
      page: { type: 'string', default: '1' }, 'line-id': { type: 'string', default: '' },
      'result-index': { type: 'string', default: '0' }, events: { type: 'boolean', default: false },
    } });
    const [operation, input] = positionals;
    if (positionals.length !== 2 || !['search', 'detail', 'line', 'resolve', 'workflow'].includes(operation)) {
      throw inputError('用法：node adapter.mjs search|detail|line|resolve|workflow 输入 [--page 1] [--line-id 2] [--result-index 0] [--events]');
    }
    const result = await execute({ operation, keyword: input, url: input, page: Number(values.page), line_id: values['line-id'], result_index: Number(values['result-index']) },
      { onStep: values.events ? value => process.stderr.write(JSON.stringify(value) + '\n') : undefined });
    process.stdout.write(JSON.stringify(result) + '\n');
  } catch (error) {
    process.stdout.write(JSON.stringify({ error: error.message, code: error.code || 'INTERNAL_ERROR' }) + '\n');
    process.exitCode = 1;
  }
}
