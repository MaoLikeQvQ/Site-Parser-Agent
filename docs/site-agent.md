# 站点解析 Agent 开发说明

文中的域名、站点标识、配置值与播放参数均为演示数据。实际运行时请使用自己的环境和当前站点返回的数据。接口清单、数据字段和 MQTV 的端到端 JSON 示例见 [数据规范与完整实例](site-agent-contracts.md)。

## 同站点复用与执行进度

已保存规则只在确认结构失效后修复，没有按天数或使用次数强制重新解析。站点身份归一化域名大小写、末尾点和 HTTP/HTTPS 默认端口；不同子域和非默认端口仍区分，发布站与内容站通过已保存的来源地址建立别名关系。同一站点的最新规则优先，即使它已失效也不会偷偷回退到更旧版本。

进行中的相同接入请求复用同一个任务；同站点不同关键词或不同操作需要等待，避免返回另一请求的结果。网络超时、源站错误和明确的空搜索不等于规则失效。

任务通过 `progress` 返回真实执行阶段：`stage`、`label`、`completed_stages` 和 `skipped_stages`。阶段包含首页、接口检查、搜索、搜索结果、播放剧集页面、最终验证和完成；重试可以返回先前阶段，失败或取消保留当时阶段，不显示估算百分比。本地规则查询显示“复用已有规则”，不伪装成重新执行了一整套 AI 探索。

普通搜索、详情、线路和播放调用不新建接入任务，网页显示本次脚本操作及其终态；历史任务的失败状态不会覆盖刚完成的本地查询。需要查看历史失败阶段时，在任务日志中选择对应记录。

## 接口优先与网页回退

首次探索先检查站点实际产生的 XHR/fetch 请求，再判断公开接口能否独立重放。观察工具只提供受限、脱敏的候选信息；依赖登录 Cookie、Authorization、临时令牌或不可复现签名的请求不作为可导出公共规则。

当前可选的 `search_api` 支持公共 GET JSON 搜索，Python 和 Node.js 使用相同字段映射：

```json
{
  "search_api": {
    "url": "https://site.example/api/search?q={query}&page={page}",
    "items_path": "data.list",
    "title_path": "name",
    "url_path": "url"
  }
}
```

路径只读取对象字段和数字下标，不执行表达式。API 返回的作品链接仍需满足站点范围约束。接口必须经过原有搜索、详情和最终重放验证才能保存；返回非 JSON、鉴权失败或结构不符时回退现有 HTML 规则，并在搜索结果中报告实际 `transport` 和回退原因。明确的 JSON 空数组是正常空搜索。详情、独立线路和播放继续使用已验证的现有规则，不据此宣称任意接口协议均已接入。

## 网页数据与脚本预览

网页使用 Ant Design 的桌面式工作区：左侧只列同站点最新规则，中间搜索和选集，右侧检查 JSON、脚本或任务日志，底部显示实际解析阶段。手机通过站点抽屉和资源/数据/脚本/日志切换使用，不将所有面板纵向堆叠。JSON 与脚本通过 CodeMirror 6 只读展示，不执行文件内容。

搜索、作品详情、线路集数和播放信息分别保存最近一次成功操作的实际结果，切换预览页签不发起站点请求。新搜索清除旧详情、线路和播放预览，切换作品清除旧线路和播放预览，切换站点清除全部结果。结构视图按需展开对象和数组，并显示字段类型；复制使用完整内容，不限于编辑器当前可见行。

点击“查看脚本”后，才通过现有文件下载接口读取当前站点所选文件；支持 Python、Node.js、规则 JSON 与 Node.js 依赖清单。切换文件或站点会取消旧请求，读取失败可以重试。在线预览不会调用模型、执行脚本或自动解析其他集数。

## 日常查询按需获取

搜索、作品详情、线路集数和真实媒体是独立操作，全部返回 JSON：

| 操作 | 输入 | 行为 |
|---|---|---|
| `search` | `keyword`、可选 `page` | 只请求搜索页并返回列表，不进入任何作品详情 |
| `detail` | 作品 `url`、可选 `line_id` | 只读取选中作品；HTML 已含全部线路集数则一次返回，否则补取选中线路 |
| `line` | 作品 `url`、`line_id` | 用户切换到尚未加载的线路时，仅获取该线路集数 |
| `resolve` | 某集页面 `url` | 复用保存的播放规则返回真实媒体地址；没有固定规则的旧站点使用浏览器嗅探 |
| `workflow` | `keyword`、可选 `result_index` | 显式诊断用完整流程；日常搜索不调用它 |

`POST /runs` 默认 `operation=search`。已接入站点命中脚本后实际执行本次搜索，成功结果写入任务的 `result`。页面显示结果列表，点击作品才请求详情。只有显式提交 `operation=workflow` 才自动进入指定结果的详情。

### 搜索 JSON

```json
{
  "request": {"method": "GET", "url": "https://site.example/search/作品名"},
  "items": [{"title": "作品名", "url": "https://site.example/v/1"}],
  "page": 1,
  "source_url": "https://site.example/search/作品名",
  "empty": false
}
```

### 详情 JSON：本页已含全部线路

```json
{
  "title": "作品名",
  "url": "https://site.example/v/1",
  "selected_line_id": "1",
  "episodes_scope": "all",
  "lines": [
    {"id": "1", "name": "线路一", "episodes_loaded": true, "episodes": [
      {"id": "1:1", "name": "第1集", "url": "https://site.example/p/1-1", "url_type": "episode_page"}
    ]},
    {"id": "2", "name": "线路二", "episodes_loaded": true, "episodes": [
      {"id": "2:1", "name": "第1集", "url": "https://site.example/p/2-1", "url_type": "episode_page"}
    ]}
  ]
}
```

这种情况只访问一次详情页，解析 HTML 内现有内容，不打开任何集数页。页面切换线路直接读取返回数组，没有网络请求。

### 详情 JSON：集数需要独立线路页

```json
{
  "title": "作品名",
  "url": "https://site.example/v/1",
  "selected_line_id": "1",
  "episodes_scope": "selected",
  "lines": [
    {"id": "1", "name": "线路一", "source_url": "https://site.example/lines/1", "episodes_loaded": true, "episodes": [
      {"id": "1:1", "name": "第1集", "url": "https://site.example/p/1-1", "url_type": "episode_page"}
    ]},
    {"id": "2", "name": "线路二", "source_url": "https://site.example/lines/2", "episodes_loaded": false, "episodes": []}
  ]
}
```

默认加载第一条，`detail` 也可指定 `line_id`。用户切换未加载线路时调用 `{"operation":"line","url":"https://site.example/v/1","line_id":"2"}`，返回 `{"detail_url":"...","line":{"id":"2","episodes_loaded":true,"episodes":[...]}}`。前端只合并该线路并保留已加载结果，再次切换不重复请求。

目前独立线路支持 GET HTML 页面：规则的 `line_url_selector` 是名称元素内部链接的 CSS，空串表示名称元素自身是链接，`null` 表示集数内嵌在详情。独立线路页必须匹配唯一的 `episode_groups` 容器。JSON 接口、动态点击和复杂协议需要另外接入，不能假装已覆盖。

## 首次 Agent 验证与脚本保存

首次接入需要实际发现网站搜索机制并验证函数，因此与日常只搜索不同：

1. 浏览器访问用户网址；发布页需要找到实际内容站和搜索表单。
2. `test_search` 提交候选规则，真正执行搜索与列表解析，取得 JSON 列表。
3. `test_detail` 只能进入上一步列表中的作品，验证详情和选中线路。页面已内嵌全部线路时直接提取。
4. `validate_adapter` 必须使用相同规则，重放函数并验证最多两个作品详情，通过才保存。

验证不会为了获取集数页面地址而逐集解析真实媒体，也不预取独立线路页的其他线路。模型不能跳过阶段直接保存。工具结果、任务记录和接口均采用 JSON。CLI stdout 为一个最终 JSON，可选 `--events` 在 stderr 输出 JSON Lines。

Python/Node.js 模板的完整函数正文与验证后的规则一起写入 `adapters/<id>/adapter.py` 和 `adapter.mjs`；同时保存 Node.js 的 `package.json`。`recipe.json` 保存规则、版本和证据。脚本格式版本为 5，托管 API 与 Python CLI 执行同一个 Python 文件；Node CLI/import 执行独立的 `.mjs` 文件。托管执行/Node 下载核对保存的 SHA-256。旧格式生成新目录，记录 `previous_id` 并保留旧文件及来源。

脚本导出 `build_search_request`、`search`、`parse_search_results`、`detail`、`parse_detail`、`parse_lines`、`parse_episodes`、`line`、`resolve` 和显式 `workflow`。纯解析函数不联网；模块函数带中文注释，可供其他 Python 程序 import。

## Node.js 独立脚本

页面提供“下载 Node.js 脚本”和“下载 Node.js 依赖清单”。把 `adapter.mjs` 与 `package.json` 放入同一目录，用 Node.js 22.12+（建议 24 LTS 或更新版本）运行：

```bash
npm install
node adapter.mjs search '示例作品'
node adapter.mjs detail 'https://site.example/v/1001.html'
node adapter.mjs line 'https://site.example/v/1001.html' --line-id 2
node adapter.mjs resolve 'https://site.example/p/1001-2-1.html'
```

也可以仅下载脚本，并在使用它的 Node 项目中安装 `cheerio@1.2.0`。脚本使用 Node 内置的 fetch、crypto 和 DNS 功能，**不依赖 Python、FastAPI、模型 API 或浏览器**；只访问资源网站、播放器和媒体清单。脚本内已嵌入声明式站点规则，不需要旁边放 `recipe.json`，也不需要 AI Key。

模块调用：

```js
import { search, detail, line, resolve } from './adapter.mjs';

const results = await search('示例作品', { page: 1 });
const info = await detail(results.items[0].url); // 默认选第一条线路
const otherLine = await line(info.url, info.lines[1].id); // 仅确实需要时调用
const media = await resolve(otherLine.line.episodes[0].url);
console.log(media.media_url, media.headers);
```

如果详情已含全部集数，直接读取 `info.lines` 切换即可，不必再次调用 `line`。模块还导出 `buildSearchRequest`、`parseSearchResults`、`parseDetail`、`parseLines`、`parseEpisodes`、`parsePlayerConfig`、`buildPlaybackRequest`、`parsePlaybackResponse` 和 `execute`。函数名采用 JavaScript camelCase，返回 JSON 字段保持与 Python 版一致；模块 import 本身不联网。`execute` 接收原接口请求对象，例如 `execute({operation:'search', keyword:'作品名', page:1})`。

CLI stdout 只包含一个最终 JSON；`--events` 将阶段 JSONL 输出到 stderr。失败输出 `{error, code}` 并以非零状态退出；`ADAPTER_RULE_ERROR` 表示规则失效，`PAGE_FETCH_ERROR` 表示网络或源站错误，`INVALID_INPUT` 表示输入不正确。独立脚本本身不自动调用 AI，使用方可根据错误代码决定是否交回托管 Agent 修复。

当前 Node 导出支持 **已验证的 HTTP 页面规则、direct 与 lucky_aes 播放协议**，覆盖当前樱花站的搜索、详情、线路与播放地址解析。需要浏览器的旧站点报 `UNSUPPORTED_TRANSPORT`；没有固定播放规则时明确报错，不会把浏览器专用规则当作 HTTP 成功。首次探索与自动修复仍由现有 FastAPI Agent 负责，成功保存时同时生成新版 Node 脚本。导出本身只表示规则转换，只有 `validation.node_validation` 才表示记录了实际 Node 运行证据。

Node 同样执行公共地址检查、逐跳重定向检查、25 秒超时、4 MB 文本上限和最多两级 HLS 清单验证。源站断流仍返回已解出的地址与清单错误，不把它当作需要重写算法。没有视频分片或解码证明就不标记播放已验证。

运行 Node 本地回归：`pnpm test:site-script`。外站实测结果与本地模拟测试分别报告。

## QuickJS 站源

MQTV 支持导出单个 `adapter.quickjs.js`，目标为具备 `catvod` 模块和 `Spider.net.req` 接口的 FongMi CatVod QuickJS 宿主。不同 TVBox 分支需要核对各自支持的 JS 站源协议。 [上游配置示例](https://github.com/FongMi/CatVodSpider/blob/main/examples/config.json) · [上游宿主接口](https://github.com/FongMi/CatVodSpider/blob/main/docs/development.md)

1. 在「脚本」中下载 QuickJS 站源脚本和 `quickjs.config.json`，将文件放到客户端可读取的同一目录。
2. 在客户端加载 `quickjs.config.json`。已有订阅时，可把其中的 `sites[0]` 加到现有 `sites`，并让 `api` 指向脚本路径。
3. 在 MQTV 站源搜索作品，打开详情后选集播放。站源提供搜索、详情和播放入口。

导出复用已保存的 MQTV 规则和 Node.js 版的查询逻辑，在盒子上由 CatVod 发出请求。脚本不要求运行 Agent 后端或安装 npm 依赖。选集时按需获取媒体 URL 和请求头，播放器负责请求清单、分片和解码。QuickJS 仅接受域名形式的媒体地址，DNS 解析由盒子宿主处理。

已有可用的 MQTV 记录可以直接导出，文件在下载时由固定模板生成。需要通用 HTML、浏览器嗅探或其他站点协议的规则暂不展示这个导出入口。

## HTTP 与浏览器

规则 `page_transport` 指定普通页面访问方式：

- `http`：通过 httpx 获取 HTML，设置普通 User-Agent 和站点 Referer，不启动浏览器。
- `browser`：确实需要执行 JavaScript 时使用受控浏览器；旧规则保留这一默认，不能未经验证就切换。

模型可以选择 `http`，但 `test_search`、`test_detail` 和最终验证都会实际使用 HTTP，不能用浏览器看到内容冒充 HTTP 验证成功。HTTP 不自动退回浏览器；失败按实际类别报告。播放 `resolve` 优先执行已保存规则；空 `playback_rules` 的站点保留浏览器嗅探。不能把集数页面地址、Blob 或加密令牌当成真实媒体地址。

HTTP 重定向逐跳验证公共地址，拒绝内网、本机、保留地址和内嵌凭据。浏览器同样逐请求校验。HTTP 超时、非成功状态和浏览器传输失败不将脚本判为过时。

## 每集播放地址与固定规则

同来源各集通常只有参数不同，保存的是解析步骤，而不是某集的媒体 URL。`playback_rules` 以播放器 JSON 的 `from` 字段为键，界面线路序号不能代替它。未知来源报结构错误并交给 AI 修订，已知来源不会每集重新调用 AI。

通用播放器的固定规则按以下流程执行。

1. `parse_player_config(html)` 读取 `player_variable` 配置所指定的本集播放器 JSON，处理 `encrypt=0/1/2` 包装编码。
2. `build_playback_request(player)` 选来源规则，把本集 token 编码到 `parser_url` 的 `{url}`，不会保存某集 token 为常量。
3. `parse_playback_response(html, rule)` 根据播放器页面两个 meta 元数据排序，使用公开脚本确认的盐值派生 AES key/IV，再解出媒体 URL。只解析数据，不执行远程 JS。
4. `resolve(url)` 返回媒体 URL 和请求头，并最多请求入口及一个子 HLS 清单；不下载分片、不批量解析其他集数。

规则示例：

```json
{
  "page_transport": "http",
  "player_variable": "player_demo",
  "playback_rules": {
    "demo_source": {
      "mode": "lucky_aes",
      "parser_url": "https://player.example/watch?url={url}",
      "key_salt": "<PLAYER_SALT>",
      "media_referer": "none"
    }
  }
}
```

`key_salt` 是播放器派生参数，示例用占位符展示字段。`media_referer` 可为 `none`、`parser`、`episode`，以已验证规则的配置为准。另支持 `mode=direct`，用于本集配置直接提供受支持媒体 URL 的站点。其他加密协议仍需新增受控实现，不能保证任意网站都能解析。

播放返回 JSON（截取主要字段）：

```json
{
  "page_url": "https://site.example/p/1001-2-1.html",
  "source": "demo_source",
  "episode_number": "1",
  "strategy": "lucky_aes",
  "rule_reused": true,
  "resolved": true,
  "media_url": "https://media.example/series/1001/episode-1.m3u8",
  "media_type": "hls",
  "headers": {"User-Agent": "<EXAMPLE_USER_AGENT>"},
  "manifest_verified": true,
  "segment_verified": false,
  "playback_verified": false,
  "verified": false,
  "duration_seconds": 1440,
  "verification_error": null
}
```

`resolved` 表示已解出地址；`manifest_verified` 表示已读取有效的分集媒体清单；分片、视频解码分别报告，旧字段 `verified` 仍表示分片验证，不能当作地址解析成功标志。源站超时、404 或无效清单保留已解出的地址并写入 `verification_error`，不触发 AI 重写；播放器参数/解码结构变化才是规则错误。地址与源站状态均可能随时间变化。

Agent 提交播放规则后，需在 `test_search → test_detail` 之后用 `test_playback` 对每条规则测试同来源至少两个不同集数；`validate_adapter` 重放采样、记录清单验证情况，再保存。普通搜索、详情和线路切换均不进行这一播放采样。导出脚本同时包含上述三个纯解析函数，普通调用无需 AI。

## 失效修复

详情结构不匹配、标题缺失、线路或集数无法提取等 `AdapterRuleError` 将当前版本标记 `stale`。旧规则、函数正文、具体错误及原调用参数交给 AI，完整验证并重放原操作成功后才保存新版。后台返回 HTTP 202、`status=repairing` 和 `run_id`，查询任务从 `result` 取得原请求结果。线路修复保留原 `line_id`，前端恢复已有作品/线路状态，不要求重新搜索。

相同失败版本和相同参数复用正在运行的修复任务；不同参数明确返回忙碌，避免丢失原请求。最新脚本优先，即使请求使用旧 ID。没有 AI 配置时明确报告需要配置，旧文件仍保留。

只有匹配明确的 `search_empty` 标记才返回正常空列表；没有匹配则报告结构不识别。已确认无结果、用户参数错误、传输失败不触发 AI。修复可用历史成功词验证流程，再重放用户原关键词，因此原词确实无结果也能正确返回空列表。

## 使用

执行前将 `API_ORIGIN` 换成启动日志里的后端地址，并用本地适配器的 ID 替换 `ADAPTER_ID`。

```bash
API_ORIGIN=https://agent-api.example
ADAPTER_ID=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb

curl -X POST "${API_ORIGIN}/api/v1/site-agent/runs" \
  -H 'Content-Type: application/json' \
  -d '{"site_url":"https://site.example/","keyword":"示例作品"}'
curl -X POST "${API_ORIGIN}/api/v1/site-agent/adapters/${ADAPTER_ID}/call" \
  -H 'Content-Type: application/json' \
  -d '{"operation":"detail","url":"https://site.example/v/1001.html"}'
```

本地脚本使用已安装后端包的环境：

```bash
backend/.venv/bin/python backend/data/site-agent/adapters/脚本ID/adapter.py search '示例作品'
backend/.venv/bin/python backend/data/site-agent/adapters/脚本ID/adapter.py detail 'https://site.example/v/1001.html'
backend/.venv/bin/python backend/data/site-agent/adapters/脚本ID/adapter.py line 'https://site.example/v/1001.html' --line-id 2
backend/.venv/bin/python backend/data/site-agent/adapters/脚本ID/adapter.py resolve 'https://site.example/p/1001-2-1.html'
```

迁移机器仍需后端包和声明的依赖（含 cryptography）；纯 HTTP 规则无需安装浏览器，浏览器模式/首次 AI 探索仍需要浏览器。已保存脚本不需要 AI Key；自动修复由托管服务负责。

根目录 `.env` 继续使用一个 `AI_BASE_URL`、一个 `AI_API_KEY` 和 `AI_MODEL`。Key 不进入规则、脚本、事件或前端；修改配置后重启。`SITE_AGENT_DATA_DIR` 指定保存位置，`SITE_AGENT_MAX_STEPS` 限制模型执行轮数，`SITE_AGENT_BROWSER_CHANNEL` 可指定浏览器渠道。

## 验证边界

后端测试用请求计数验证搜索不读详情、内嵌详情不额外请求、独立线路只取所选线路、HTTP 不启动浏览器、网络故障不触发 AI，以及修复重放原请求。网页测试验证列表后点击详情、内嵌线路切换无请求、未加载线路按需请求和已加载线路复用。樱花站 HTTP 实测与模拟测试分别保存、报告；独立线路页面的模拟验证不等于任意外站已接入。

服务默认监听本机，未提供公网鉴权、多租户隔离或完整恶意站点沙箱。取消在当前网络操作后生效，重启标记未完成任务中断，不自动请求模型。

### MQTV 站点接入

MQTV 的搜索页面依赖 POST 流式接口。对此站点，宿主使用已核实的公开查询协议，读取站点当前公开点播源，再请求非流式 JSON 搜索。选中作品后才读取该来源的详情和集数，选集后才解析该集的媒体地址。同名作品来自不同点播源时分别列出。Python 和 Node.js 导出使用同一协议，继续沿用已有规则复用机制。
