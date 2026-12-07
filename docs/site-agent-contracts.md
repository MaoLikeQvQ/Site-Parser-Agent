# 站点解析 Agent 数据规范与完整实例

本文描述当前实现的接口、任务、站点规则、解析结果和导出格式。案例中的站点、播放器与媒体地址统一使用保留的 `.example` 域名。MQTV 案例沿用现有协议和导出结构，配置值、站源 key、播放器盐值、标识、时间与校验值均使用演示数据或占位符。通用 HTML 案例展示多线路与网页回退。

## 阅读路径

| 我需要做什么 | 看哪一节 |
| --- | --- |
| 接入站点、轮询执行状态或复用已有脚本 | [接口清单](#接口清单) · [任务与进度](#任务与进度) |
| 实现搜索、详情、线路和播放页面 | [解析结果](#解析结果) |
| 保存规则、查看版本或生成脚本 | [站点规则](#站点规则) · [适配器与导出文件](#适配器与导出文件) |
| 把同一份规则接到盒子 | [QuickJS 站源实例](#quickjs-站源实例) |
| 处理错误、回退和修复 | [错误与规则修复](#错误与规则修复) |

```mermaid
flowchart LR
  A["站点 URL 和关键词"] --> B["接入任务"]
  B --> C["验证并保存站点规则"]
  C --> D["搜索结果 items"]
  D --> E["详情 lines"]
  E --> F["线路 episodes"]
  F --> G["选集 resolve"]
  G --> H["媒体地址、请求头和验证证据"]
  C --> I["Python / Node.js / 支持时导出 QuickJS"]
```

已保存的规则可以直接从搜索开始。站点规则和结果对象是项目的数据模型，QuickJS 脚本在盒子入口将结果映射为 CatVod 字段。同一个作品的搜索结果 URL、详情 URL、线路页 URL 和集数页 URL 各有用途，选集后才解析真正的媒体 URL。

## 接口清单

前端与 API 的本机地址以各自的启动日志为准。开发前端代理 `/api`、`/docs` 和 `/openapi.json`。当前路由没有应用层认证，默认绑定本机。请求体使用 `application/json`。`{id_}` 是路径参数，调用时替换成真实任务或适配器 ID。

| 方法与路径 | 输入 | 成功响应 | 已实现的业务错误 |
| --- | --- | --- | --- |
| `GET /api/v1/health` | 无 | `200` 健康对象 | |
| `GET /api/v1/meta` | 无 | `200` 协议版本与能力 | |
| `GET /api/v1/site-agent/config` | 无 | `200` AI 配置状态 | |
| `POST /api/v1/site-agent/runs` | `RunRequest` | `202` 接入任务，可能复用进行中的任务 | `400`、`409`、`422`、`503` |
| `GET /api/v1/site-agent/runs` | 无 | `200` 最新 50 条任务以内的数组，无 `events` | |
| `GET /api/v1/site-agent/runs/{id_}` | 任务 ID | `200` 任务对象，附按插入顺序排列的 `events` | `404` |
| `POST /api/v1/site-agent/runs/{id_}/cancel` | 任务 ID，无请求体字段 | `200` 任务快照 | `404` |
| `GET /api/v1/site-agent/adapters` | 无 | `200` 适配器数组，新保存的在前 | |
| `POST /api/v1/site-agent/adapters/{id_}/call` | 适配器 ID 与 `AdapterCall` | `200` 解析结果，或 `202` 修复任务引用 | `400`、`404`、`409`、`422`、`502`、`503` |
| `GET /api/v1/site-agent/adapters/{id_}/files/{kind}` | 适配器 ID 与文件名 | `200` 文件内容 | `404`、`409` |

系统接口的三个独立响应示例。配置状态只返回是否配置、模型名和提示文案。

```json
{"status": "ok", "service": "agent-learning-backend"}
```

```json
{
  "protocolVersion": "1",
  "backendVersion": "0.1.0",
  "capabilities": ["site-agent.runs", "site-agent.adapters", "health", "meta"]
}
```

```json
{
  "configured": false,
  "model": null,
  "message": "请在后端环境配置 AI_BASE_URL、AI_API_KEY 和 AI_MODEL。"
}
```

OpenAPI 描述了请求校验和系统响应。站点任务、解析结果和下载接口有些响应未在 OpenAPI 声明具体模型，且修复用的动态 `202` 由路由实现。本文的这些结构以处理函数和实际返回为依据。服务运行后可通过后端的 `/openapi.json` 查看 OpenAPI。 [站点路由](../backend/app/api/v1/site_agent.py) · [请求模型](../backend/app/site_agent/schemas.py)

## 任务与进度

### 提交接入任务

`POST /api/v1/site-agent/runs`

```json
{"site_url": "http://mqtv.example", "keyword": "示例作品", "operation": "search"}
```

| 字段 | 约束 |
| --- | --- |
| `site_url` | 必填，8–2000 字符。路由要求 HTTP(S) 和有效站点地址，无内嵌账号密码 |
| `keyword` | 1–100 字符，可省略，省略时使用后端默认搜索词 |
| `operation` | `search` 或 `workflow`，默认 `search` |

请求模型会去除首尾空白，并拒绝额外字段。首次接入会验证详情、线路和集数再保存规则，即使用户的 `operation` 是 `search`，也只把搜索结果作为任务的最终 `result`。已有规则可直接调用 `/adapters/{id_}/call`。相同站点、关键词、操作和待重放请求的进行中任务共用一个任务 ID。站点归一化后允许 HTTP/HTTPS 默认端口互认，非默认端口仍区分。已保存的来源站与实际内容站可组成别名。

### 查询任务详情

下面是成功任务的结构示例，`events` 选取完成阶段的一条进度事件。提交时通常返回 `queued` 快照，`adapter_id` 为 `null`，尚无 `result`、`workflow` 或 `events`。

```json
{
  "id": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "site_url": "http://mqtv.example",
  "keyword": "示例作品",
  "operation": "search",
  "repair_of": null,
  "resume_request": null,
  "test_keyword": "示例作品",
  "reused": false,
  "progress": {
    "stage": "completed",
    "label": "解析完成",
    "completed_stages": ["api", "search", "search_results", "episodes", "validating", "completed"],
    "skipped_stages": ["homepage"]
  },
  "status": "succeeded",
  "created_at": "2026-12-07T08:00:00+00:00",
  "updated_at": "2026-12-07T08:00:05+00:00",
  "error": null,
  "adapter_id": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "result": {
    "request": {"method": "POST", "url": "http://mqtv.example/api/search"},
    "source_url": "http://mqtv.example/api/search",
    "page": 1,
    "items": [
      {"title": "示例作品第五季", "url": "http://mqtv.example/watch?source=demo&id=1001"}
    ],
    "empty": false,
    "transport": "json_api"
  },
  "workflow": null,
  "events": [
    {
      "kind": "progress",
      "message": "解析完成",
      "data": {
        "stage": "completed",
        "label": "解析完成",
        "completed_stages": ["api", "search", "search_results", "episodes", "validating", "completed"],
        "skipped_stages": ["homepage"]
      },
      "at": "2026-12-07T08:00:05+00:00"
    }
  ]
}
```

- `status` 有 `queued`、`running`、`succeeded`、`failed`、`cancelled`、`interrupted`。取消请求在当前网络操作结束后处理。服务重启将遗留的进行中任务标为 `interrupted`。
- `progress.stage` 有 `homepage`、`api`、`search`、`search_results`、`episodes`、`validating`、`reusing`、`completed`。失败和取消保留当时的进度，旧记录可能没有 `progress`。阶段表示实际执行情况。
- `result` 的结构跟随 `operation`。成功的 `workflow` 任务也在 `workflow` 字段带回同一结果，其他成功任务通常返回 `workflow: null`。失败原因在 `error`，修复请求保留 `repair_of` 和 `resume_request`。
- `events[].data` 随 `kind` 变化，也可为 `null`。例如 `progress` 带进度对象，`workflow_step` 带 `{"stage":"search","result":{}}` 形状的步骤结果，`tool_result` 带工具结果；工具错误对象包含 `error` 和 `stage`。当前事件还包括 `started`、`model`、`explanation`、`tool_start`、`reused`、`repair`、`completed`、`failed`、`cancel_requested`、`cancelled`。

[任务运行逻辑](../backend/app/site_agent/agent/runtime.py) · [任务和事件持久化](../backend/app/site_agent/store.py)

## 解析结果

以下五种操作共用 `POST /api/v1/site-agent/adapters/{id_}/call`。返回值直接是各操作的 JSON 对象。适配器 ID 从任务的 `adapter_id` 或适配器列表获取。后端调用时以该站点最新适配器为准。

| 字段 | 约束 |
| --- | --- |
| `operation` | 必填，`search`、`detail`、`line`、`resolve` 或 `workflow` |
| `keyword` | `search` 和 `workflow` 必填，最多 100 字符 |
| `url` | `detail`、`line`、`resolve` 必填，最多 3000 字符 |
| `page` | 整数 1–100，默认 1。MQTV 的聚合搜索使用第 1 页 |
| `result_index` | 整数 0–99，默认 0，`workflow` 用它选中搜索结果 |
| `line_id` | 最多 100 字符，`line` 必填，`detail` 可指定，省略时默认第一条 |

### 搜索 search

```json
{"operation": "search", "keyword": "示例作品", "page": 1}
```

```json
{
  "request": {"method": "POST", "url": "http://mqtv.example/api/search"},
  "source_url": "http://mqtv.example/api/search",
  "page": 1,
  "items": [
    {"title": "示例作品第五季", "url": "http://mqtv.example/watch?source=demo&id=1001"}
  ],
  "empty": false,
  "transport": "json_api"
}
```

下一步用 `items[].url` 查询详情。空结果的 `items` 为 `[]`，`empty` 为 `true`。JSON 接口成功会报告 `transport: "json_api"`。候选接口失效且 HTML 回退成功时，结果可带 `transport: "html"` 和 `api_fallback`。纯 HTML 搜索可能省略这两个字段。`source_url` 是实际读取地址，`request` 记录所用的请求方法与请求地址。

### 详情 detail

```json
{"operation": "detail", "url": "http://mqtv.example/watch?source=demo&id=1001"}
```

```json
{
  "title": "示例作品第五季",
  "url": "http://mqtv.example/watch?source=demo&id=1001",
  "selected_line_id": "1",
  "episodes_scope": "all",
  "lines": [
    {
      "id": "1",
      "name": "示例线路",
      "episodes_loaded": true,
      "episodes": [
        {
          "id": "1:1",
          "name": "第1集",
          "url": "http://mqtv.example/watch?source=demo&id=1001&index=0",
          "url_type": "episode_page"
        }
      ]
    }
  ]
}
```

MQTV 搜索以来源和作品 ID 区分结果，一个搜索条目对应一个点播来源。线路 ID 是字符串，剧集 ID 采用 `线路ID:序号`。MQTV 集数地址里的 `index` 从 0 开始。通用 HTML 的 `episodes_scope` 可以为 `"all"` 或 `"selected"`。后一种情况下，未读取的线路会带 `source_url`、`episodes_loaded: false` 和空剧集数组。

通用 HTML 详情会为未加载线路保留以下字段。

```json
{
  "id": "2",
  "name": "备用线路",
  "source_url": "https://site.example/v/1001/line/2",
  "episodes_loaded": false,
  "episodes": []
}
```

### 线路 line

沿用通用 HTML 的独立线路页示例。优先展示详情已返回的剧集，用户切换到未加载线路时再发请求。

```json
{"operation": "line", "url": "https://site.example/v/1001", "line_id": "2"}
```

```json
{
  "detail_url": "https://site.example/v/1001",
  "line": {
    "id": "2",
    "name": "备用线路",
    "source_url": "https://site.example/v/1001/line/2",
    "episodes_loaded": true,
    "episodes": [
      {"id": "2:1", "name": "第1集", "url": "https://site.example/v/1001/2/1", "url_type": "episode_page"}
    ]
  }
}
```

`url` 传作品详情 URL，服务用 `line_id` 选线路。前端可按 `line.id` 合并这一条结果。`source_url` 在独立线路页使用，内嵌线路和 MQTV 线路可以省略。

### 播放解析 resolve

```json
{"operation": "resolve", "url": "http://mqtv.example/watch?source=demo&id=1001&index=0"}
```

```json
{
  "page_url": "http://mqtv.example/watch?source=demo&id=1001&index=0",
  "source": "demo",
  "strategy": "libretv_api",
  "rule_reused": true,
  "resolved": true,
  "media_url": "https://media.example/series/1001/episode-1.m3u8",
  "media_type": "hls",
  "headers": {"User-Agent": "<EXAMPLE_USER_AGENT>"},
  "manifests": [
    {
      "url": "https://media.example/series/1001/episode-1.m3u8",
      "headers": {"User-Agent": "<EXAMPLE_USER_AGENT>"},
      "duration_seconds": 1440,
      "master": false,
      "segments": 240,
      "endlist": true,
      "encrypted": false
    }
  ],
  "manifest_verified": true,
  "segment_verified": false,
  "playback_verified": false,
  "verified": false,
  "duration_seconds": 1440,
  "verification_error": null,
  "note": "站点返回了媒体地址。仅检查 HLS 清单。"
}
```

| 字段 | 使用规范 |
| --- | --- |
| `resolved` / `media_url` / `headers` | 是否取得媒体地址，以及播放器应使用的地址和请求头。地址按集解析，可能随时间变化 |
| `media_type` | 固定规则可返回 `hls`、`mp4`、`flv`、`mpd`。浏览器嗅探未找到合适的 HLS 地址时，`media_url` 和 `media_type` 可为 `null` |
| `strategy` / `rule_reused` | `libretv_api`、`direct`、`lucky_aes` 使用固定规则。Python 的 `browser_sniff` 代表浏览器观察 |
| `manifest_verified` | 取得有效且包含分片的媒体清单。固定 HLS 规则最多读取入口和一个子清单 |
| `segment_verified` / `playback_verified` | 浏览器分片关联和同一播放环境中的解码推进证据。固定规则只检查清单，两项均为 `false` |
| `verified` | 兼容字段，跟随分片验证 |
| `duration_seconds` / `verification_error` | 采样到的清单时长和固定规则检查错误，均可能为 `null` |

通用固定规则还会带 `resource_id`、`source_id`、`episode_number`、`parser_url`。浏览器嗅探可以带 `media_requests`、`video`、`request_failures`，清单条目可带 `status` 和 `frame_url`。长度、分片和解码状态均为采样证据。若已解出地址但 HLS 请求出错，保留 `media_url`，并在 `verification_error` 给出原因。

### 完整流程 workflow

```json
{"operation": "workflow", "keyword": "示例作品", "page": 1, "result_index": 0}
```

```json
{
  "schema_version": 2,
  "site_url": "http://mqtv.example",
  "keyword": "示例作品",
  "search": {
    "request": {"method": "POST", "url": "http://mqtv.example/api/search"},
    "source_url": "http://mqtv.example/api/search",
    "page": 1,
    "items": [
      {"title": "示例作品第五季", "url": "http://mqtv.example/watch?source=demo&id=1001"}
    ],
    "empty": false,
    "transport": "json_api"
  },
  "selected_result": {"title": "示例作品第五季", "url": "http://mqtv.example/watch?source=demo&id=1001"},
  "detail": {
    "title": "示例作品第五季",
    "url": "http://mqtv.example/watch?source=demo&id=1001",
    "selected_line_id": "1",
    "episodes_scope": "all",
    "lines": [
      {
        "id": "1",
        "name": "示例线路",
        "episodes_loaded": true,
        "episodes": [
          {"id": "1:1", "name": "第1集", "url": "http://mqtv.example/watch?source=demo&id=1001&index=0", "url_type": "episode_page"}
        ]
      }
    ]
  },
  "address_type": "episode_page"
}
```

`workflow` 到详情和可取得的集数页地址为止。普通工作流遇到合法的空搜索时，`selected_result` 和 `detail` 均为 `null`。首次接入还需要可验证的搜索和详情样本。播放指定集数仍调用 `resolve`。

[Python 结果实现](../backend/app/site_agent/adapters/script_template.py) · [MQTV 结果实现](../backend/app/site_agent/sources/libretv.py) · [网页消费类型](../frontend/src/features/site-agent/api/contracts.ts)

## 站点规则

### 通用 HTML 与公共 GET JSON 搜索

下面是一组可通过 `SiteSpec` 模型校验的示例。通用规则可在公开 GET JSON 搜索与已验证的 HTML 搜索之间回退，详情和线路仍按配置的 HTML 选择器运行。

```json
{
  "name": "示例站",
  "base_url": "https://site.example/",
  "search_url": "https://site.example/search?q={query}&page={page}",
  "search_api": {
    "url": "https://site.example/api/search?q={query}&page={page}",
    "items_path": "data.list",
    "title_path": "name",
    "url_path": "detail_url"
  },
  "search_item": ".result",
  "search_title": "h2",
  "search_link": "a[href]",
  "search_empty": ".no-results",
  "detail_title": "h1",
  "line_names": ".line-tabs a",
  "episode_groups": ".episodes",
  "episode_links": "a[href]",
  "page_transport": "http",
  "line_url_selector": "",
  "player_variable": "player_demo",
  "playback_rules": {
    "line_a": {"mode": "direct", "parser_url": "", "key_salt": "<PLAYER_SALT>", "media_referer": "none"},
    "line_b": {
      "mode": "lucky_aes",
      "parser_url": "https://player.example/watch?url={url}",
      "key_salt": "<PLAYER_SALT>",
      "media_referer": "parser"
    }
  }
}
```

公开搜索 API 的这条响应与上面的字段路径对应。

```json
{"data": {"list": [{"name": "示例作品", "detail_url": "/v/1001"}]}}
```

- 搜索模板必须包含 `{query}`，`{page}` 可选。JSON 搜索的 `items_path: ""` 表示根数组。字段路径支持点分隔的字段名与数字下标，`url_path` 映射到详情页面地址。依赖凭据、Cookie 或不可复用签名的请求无法作为公共搜索规则。验证期间发生接口回退时，保存通过验证的网页规则，并移除不可用的接口配置。
- `search_api` 默认为 `null`。`search_title: ""` 取结果项文本，`search_link: ""` 取结果项自身链接。`search_empty` 应使用能明确表示无结果的选择器，默认空字符串。
- `line_url_selector: null` 表示详情内嵌剧集，`""` 取线路项自身的链接，非空值定位线路项内的链接。线路名与剧集组按顺序对应。
- `page_transport` 支持 `http` 和 `browser`，默认 `browser`。HTTP 运行时按保存的访问方式执行。浏览器用于确需 JavaScript 的站点，以及 Python 无固定播放规则时的播放观察。
- `playback_rules` 默认为空对象，最多 30 条，按播放器配置的 `from` 匹配，`*` 为默认规则。`direct` 读取本集配置里的媒体地址，`lucky_aes` 需要含 `{url}` 的播放器模板。`media_referer` 支持 `none`、`parser`、`episode`。规则保存可复用的来源与解析方式，本集地址或临时参数由执行时取得。

通用规则模型拒绝额外字段。站名为 1–100 字符，`base_url` 最多 2000 字符，请求模板最多 3000 字符，CSS 选择器最多 300 字符，JSON 字段路径最多 200 字符。播放器变量为最长 80 字符的 JavaScript 标识符形式。各字段默认值见 [站点规则模型](../backend/app/site_agent/schemas.py)。

### MQTV 已保存规则

`LibreTVSpec` 由宿主为已核实的站点选择。MQTV 先读取公开源列表，再用专用 POST 协议搜索，详情和播放也使用该协议。这个分支的输入与通用 HTML 规则不同，输出继续复用上面的搜索、详情、线路、播放对象。

```json
{
  "protocol": "libretv",
  "name": "MQTV",
  "base_url": "http://mqtv.example",
  "page_transport": "http"
}
```

MQTV 专用规则的 `base_url` 仅接受后端实现登记的 HTTP(S) 站点地址。示例中的 `mqtv.example` 用来展示字段结构。实际接入请使用已登记的站点地址，导出时使用已保存的规则。`page_transport` 固定为 `http`。站点要求授权时停止公开查询。

| MQTV 源站接口 | 主要输入 | 供适配器消费的字段 |
| --- | --- | --- |
| `GET /api/status` | 无 | `passwordRequired`、`defaultSources[]` |
| `POST /api/search` | `wd`、`sources[]`、`filterAdult: true` | `list[]` 内的 `sourceKey`、`vodId`、`name`，可选 `failures` |
| `GET /api/detail` | `id` 与 JSON 序列化后的 `source` | `videoInfo`、`episodes[]` |
| `POST /api/play` | `source`、`episode` | `url`，仅 `t4` 和 `drpy` 来源使用 |

这些是源站字段。导出脚本使用公开、非成人来源，在设备端转换为项目的结果对象。 [MQTV 协议实现](../backend/app/site_agent/sources/libretv.py) · [共享 JavaScript 逻辑](../backend/app/site_agent/adapters/libretv_core.mjs)

### Agent 工具数据

| 工具 | 输入 | 主要输出 |
| --- | --- | --- |
| `open_page` | `url` | 页面 URL、标题、截取的 HTML 和可用的网络观察 |
| `select_elements` | `selector` | 当前页面选择器命中信息 |
| `submit_search` | `selector`、`keyword` | 实际提交后的页面与可用网络观察 |
| `inspect_requests` | 空对象 | `requests` 与 `scope`。每条公开 GET JSON 观察含 `url`、`method`、`status`、`content_type`，以及 `sample` 或 `sample_unavailable` |
| `inspect_player` | `url` | 浏览器的媒体、清单、分片与视频观察 |
| `test_search` | `SiteSpec` | 搜索结果，附 `stage: "search_results"` |
| `test_detail` | `url`、可选 `line_id` | 详情结果，附 `stage: "detail"` |
| `test_playback` | 来自详情的集数 `url` | 固定规则的播放解析结果 |
| `validate_adapter` | 与候选验证相同的 `SiteSpec` | `adapter_id`、`validation`、`workflow`、`result` |

详情只能使用候选搜索提取的结果 URL。固定播放规则保存前，按每条规则对同一来源至少两个不同集数采样。错误会回传给模型用于修订。MQTV 则由宿主走已知公开协议的验证分支。 [站点规则模型](../backend/app/site_agent/schemas.py) · [工具协议](../backend/app/site_agent/agent/tools.py)

## 适配器与导出文件

`recipe.json` 的版本 5 示例。SHA-256 字符串是演示值，实际文件由程序生成并计算校验值。`validation` 记录保存当时的采样证据。

```json
{
  "id": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "format_version": 5,
  "spec": {
    "protocol": "libretv",
    "name": "MQTV",
    "base_url": "http://mqtv.example",
    "page_transport": "http"
  },
  "validation": {
    "keyword": "示例作品",
    "search_count": 1,
    "detail_count": 1,
    "search_transport": "json_api",
    "stages": ["search", "search_results", "detail", "lines", "episodes"],
    "scope": "已验证 MQTV 公开搜索接口及一部作品的线路、集数。",
    "warnings": []
  },
  "node_script_sha256": "1111111111111111111111111111111111111111111111111111111111111111",
  "node_package_sha256": "2222222222222222222222222222222222222222222222222222222222222222",
  "node_export": {
    "runtime": "node >=22.12",
    "transport": "http",
    "browser_sniff": false,
    "validation": "同规则导出；仅 validation.node_validation 字段表示实际 Node 运行验证。"
  },
  "script_sha256": "3333333333333333333333333333333333333333333333333333333333333333",
  "source": "libretv_api",
  "created_at": "2026-12-07T08:00:05+00:00",
  "status": "ready",
  "source_site_url": "http://mqtv.example",
  "previous_id": null
}
```

- `format_version: 5` 是保存格式，`workflow.schema_version: 2` 是流程对象版本，`meta.protocolVersion: "1"` 是 API 协议版本。版本修复或旧格式升级可保存为新 ID，并通过 `previous_id` 关联旧版。
- 适配器列表的 `status` 可变成 `stale`，此时 SQLite 记录还会带 `last_error`、`failed_at`。导出的 `recipe.json` 是保存时的快照，适配器的当前可用状态应从列表读取。
- `validation.search_transport`、`api_fallback` 和播放证据按实际验证出现。通用规则可带 `playback_samples` 和 `playback_rule_sources`。生成 Node 文件表示能够导出模板，执行证据单独核对。
- 列表接口会对支持 QuickJS 的就绪记录附加 `quickjs_export: true`。这个标记来自当前导出能力，`recipe.json` 里没有该字段。

| `kind` | 内容 | 使用条件 |
| --- | --- | --- |
| `recipe.json` | 规则、保存版本、采样证据和校验值 | 用于阅读和检查 |
| `adapter.py` | 已嵌入规则的 Python 脚本 | 需要安装项目后端包及依赖 |
| `adapter.mjs` | 已嵌入规则的 Node.js 脚本 | Node.js 22.12+ |
| `package.json` | Node 脚本的依赖清单 | 和 Node 脚本放在同一目录安装依赖 |
| `adapter.quickjs.js` | 单文件 CatVod 站源脚本 | 当前限就绪的 MQTV 规则，下载时生成 |
| `quickjs.config.json` | CatVod 站源订阅配置 | 与 QuickJS 脚本同目录加载，或将该 `sites` 条目合入已有订阅 |

Node.js 导出配套的 `package.json` 如下。

```json
{
  "name": "site-agent-adapter",
  "version": "1.0.0",
  "private": true,
  "type": "module",
  "engines": {"node": ">=22.12"},
  "dependencies": {"cheerio": "1.2.0"}
}
```

托管 API 执行前验证 Python 脚本哈希。文件路由下载 Node.js 脚本与依赖清单时核对相应哈希。QuickJS 用固定模板和已验证规则在请求时生成，功能不要求修改旧版适配器记录。 [脚本保存与校验](../backend/app/site_agent/adapters/scripts.py) · [文件路由](../backend/app/api/v1/site_agent.py)

## QuickJS 站源实例

这是 MQTV 的 `quickjs.config.json` 结构示例。`key` 用演示值表示站源的唯一标识。它注册一条 `type: 3` 站源，指向同目录的一份 JS。盒子通过 CatVod 宿主调用网络与站源方法。

```json
{
  "sites": [
    {
      "key": "demo-site-key",
      "name": "MQTV",
      "type": 3,
      "api": "./adapter.quickjs.js",
      "searchable": 1,
      "quickSearch": 1,
      "filterable": 0
    }
  ]
}
```

### searchContent 返回作品

```json
{
  "page": 1,
  "pagecount": 1,
  "list": [
    {"vod_id": "http://mqtv.example/watch?source=demo&id=1001", "vod_name": "示例作品第五季"}
  ]
}
```

### detailContent 返回线路与剧集

```json
{
  "list": [
    {
      "vod_id": "http://mqtv.example/watch?source=demo&id=1001",
      "vod_name": "示例作品第五季",
      "vod_play_from": "示例线路",
      "vod_play_url": "第1集$http%3A%2F%2Fmqtv.example%2Fwatch%3Fsource%3Ddemo%26id%3D1001%26index%3D0"
    }
  ]
}
```

### playerContent 返回播放器参数

```json
{
  "parse": 0,
  "jx": 0,
  "url": "https://media.example/series/1001/episode-1.m3u8",
  "header": {"User-Agent": "<EXAMPLE_USER_AGENT>"}
}
```

| 项目字段 | CatVod 使用方式 |
| --- | --- |
| `items[].title`、`items[].url` | 分别映射到 `vod_name` 和 `vod_id` |
| `lines[0].name` | 映射到 `vod_play_from`。线路名称中的 `#`、`$` 替换为 `·` |
| `episodes[].name`、`episodes[].url` | 组成 `集名$编码后的集数页URL`，多集用 `#` 连接。播放器入口按所选集数 ID 解码并调用解析 |
| `media_url`、`headers` | 分别映射到 `url`、`header`，`parse: 0` 和 `jx: 0` 配合直接媒体地址 |

当前脚本使用 FongMi CatVod QuickJS 宿主的 `catvod` 和 `Spider.net.req`。脚本直接向 MQTV 发送请求，播放器负责加载清单、分片及解码。已在 QuickJS-NG 0.18.0 与模拟 CatVod 宿主组合下连真实源站验证搜索、详情、集数和 HLS 清单。盒子实机导入和播放仍待验证。 [导出模板](../backend/app/site_agent/adapters/quickjs_template.mjs) · [上游订阅配置](https://github.com/FongMi/CatVodSpider/blob/main/examples/config.json)

## 错误与规则修复

| 情况 | HTTP 响应及处理 |
| --- | --- |
| 业务参数无效 | `400`，`detail` 为字符串 |
| 请求模型校验失败 | `422`，`detail` 为校验错误数组 |
| 任务、适配器、导出类型或文件缺失 | `404` |
| 查询或任务忙碌 | `409` |
| Node 导出文件校验失败 | 下载接口 `409` |
| 托管查询遇到站点或浏览器执行故障 | 直接调用接口 `502`。已创建的后台任务在查询任务接口返回 `failed` 状态 |
| 接入或修复所需的模型不可用 | `503` |
| 站点结构失效且已开始修复 | 解析调用接口 `202`，从 `run_id` 轮询，成功时读取任务的 `result` |

```json
{
  "status": "repairing",
  "run_id": "cccccccccccccccccccccccccccccccc",
  "message": "本地脚本出现解析错误，正在修订；成功后自动重试原请求并返回 JSON，旧版本保留。"
}
```

```json
{"detail": "适配器不存在。"}
```

```json
{
  "detail": [
    {
      "type": "greater_than_equal",
      "loc": ["body", "page"],
      "msg": "Input should be greater than or equal to 1",
      "input": 0,
      "ctx": {"ge": 1}
    }
  ]
}
```

修复会保存申请修复时的原调用参数，验证后重放，生成带 `previous_id` 的新版。有效的空列表、源站暂时错误和网络失败保持各自含义。已解析的媒体地址即使清单检查失败，也可随错误证据一同返回。

独立 CLI 在标准输出返回一个 JSON。Node 失败返回 `error` 和 `code`，常见值有 `INVALID_INPUT`、`PAGE_FETCH_ERROR`、`ADAPTER_RULE_ERROR`、`UNSUPPORTED_TRANSPORT` 和 `INTERNAL_ERROR`。Python 执行失败返回 `status: "failed"`、`operation` 与 `error`，参数解析失败时允许省略 `operation`。两者以非零退出码报告失败。 [托管错误映射](../backend/app/api/v1/site_agent.py) · [Python CLI](../backend/app/site_agent/cli.py) · [Node.js 模板](../backend/app/site_agent/adapters/script_template.mjs)

## 工程与数据存放

| 位置 | 职责 |
| --- | --- |
| `backend/app/api/v1/` | API 路由与系统接口 |
| `backend/app/site_agent/agent/` | 模型工具、进度、接入、验证和修复 |
| `backend/app/site_agent/adapters/` | 规则内嵌、脚本执行与导出模板 |
| `backend/app/site_agent/network/`、`sources/` | HTTP、受控浏览器、媒体证据和站点协议 |
| `frontend/src/features/site-agent/` | 接口类型与请求、工作台、资源、任务和脚本预览 |
| `backend/data/site-agent/agent.db` | 默认 SQLite 位置，表为 `runs`、`events` 和 `adapters` |
| `backend/data/site-agent/adapters/<id>/` | 保存规则、Python 脚本、Node 脚本与依赖清单。旧版本保留各自 ID 和目录 |
| `backend/tests/`、`frontend/tests/`、`output/` | 本地测试和诊断产物，全部纳入 Git 忽略 |

根目录 `.env` 由后端启动命令读取。模型用 `AI_BASE_URL`、`AI_API_KEY`、`AI_MODEL` 配置。`SITE_AGENT_DATA_DIR` 可覆盖默认存储位置，`SITE_AGENT_MAX_STEPS` 支持 1–60，`SITE_AGENT_BROWSER_CHANNEL` 可指定浏览器渠道。模型凭据和本地数据随运行环境管理，Git 保留 `.env.example`、源码和依赖锁文件。项目在根目录用 pnpm workspace 管理前端与 Node.js 工具依赖。可用 `pnpm dev` 启动、`pnpm build` 构建，保有本地测试时可执行 `pnpm test` 与 `pnpm test:frontend`。 [启动与验证](../README.md) · [环境模板](../.env.example) · [忽略规则](../.gitignore) · [开发说明](site-agent.md)
