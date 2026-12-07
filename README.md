# Site Parser Agent

Site Parser Agent 是一个影视站点解析工具，用于发现、核对和整理有权使用的影视资源信息。输入站点地址和搜索词，Agent 会验证搜索、详情、线路和播放规则，并保存为可复用的解析脚本。

项目可为 MQTV-Desktop 等播放应用准备结构化的资源数据。Site Parser Agent 负责收集作品、线路和剧集信息，并按需解析媒体地址与请求头。使用时由具体应用接入这些结果，再交给应用自己的播放器。

[配合 MQTV-Desktop 使用](#配合-mqtv-desktop-使用) · [数据规范与完整实例](docs/site-agent-contracts.md) · [免责声明](#免责声明)

## 功能清单

### 站点接入与规则管理

- **自动探索**。通过模型工具调用和受控浏览器观察站点，验证搜索、详情、线路与集数页的解析规则。
- **接口优先，网页回退**。优先尝试可独立调用的公开 JSON 接口。接口不可用时，使用已验证的网页规则。
- **复用与修复**。已有站点直接调用本地规则。确认解析结构失效时，托管 Agent 可以修复并重试原请求，保留旧版和验证记录。网络故障和正常空结果有各自的状态。
- **任务进度与日志**。查看首页、接口检查、搜索、结果、剧集和验证等实际阶段，支持查询历史、请求取消，以及在服务重启后标记中断任务。

### 搜索、选集与播放解析

- **搜索作品**。返回标题和详情地址，选中作品后才读取详情。
- **读取详情、线路与剧集**。详情已包含集数时直接复用，独立线路按需加载。
- **解析指定剧集**。优先执行已保存的播放规则，也支持符合条件的浏览器媒体观察。结果可包含媒体 URL、请求头和 HLS 清单证据。
- **查看和复制数据**。桌面与移动工作台支持查看 JSON、预览和下载脚本，以及复制媒体地址。JSON 可在 CodeMirror 代码视图和可展开的结构视图之间切换。

### 脚本导出与应用接入

| 方式 | 产物或入口 | 用途 |
| --- | --- | --- |
| 规则与证据 | `recipe.json` | 查看站点规则、验证范围和版本关联 |
| Python | `adapter.py` | 使用已安装本项目依赖的 Python 环境，通过 CLI 或模块调用 |
| Node.js | `adapter.mjs`、`package.json` | 安装依赖后独立运行已验证的 HTTP 规则，要求 Node.js 22.12+ |
| QuickJS | `adapter.quickjs.js`、`quickjs.config.json` | 当前支持 MQTV 站点协议，可由提供 FongMi CatVod QuickJS 接口的盒子客户端加载 |
| HTTP API | `/api/v1/site-agent/` | 提交任务、读取进度和日志、下载文件，或调用搜索、详情、线路与播放解析 |

各导出复用已保存的站点规则。盒子脚本负责将搜索、详情和播放结果映射到 CatVod 站源字段。MQTV 站点协议已在 QuickJS 和模拟 CatVod 宿主中完成查询与 HLS 清单检查，盒子实机导入与播放仍待验证。 [QuickJS 使用说明](docs/site-agent.md#quickjs-站源) · [接口与结果示例](docs/site-agent-contracts.md)

## 配合 MQTV-Desktop 使用

1. **验证资源站点**。在 Agent 工作台输入有权访问的站点地址和搜索词，验证作品、详情、线路和剧集，并保存解析规则。
2. **在桌面端接入解析结果**。为 MQTV-Desktop 实现接入层，通过 HTTP API 或运行环境支持的导出脚本获取搜索、详情和线路数据，再映射到桌面端的资源模型。
3. **在桌面端播放**。用户选中剧集时，由接入层调用 `resolve` 取得该集的 `media_url` 和 `headers`，交给 MQTV-Desktop 的播放器加载与播放。 [解析结果数据结构](docs/site-agent-contracts.md#解析结果)

以上是桌面端的接入流程。MQTV-Desktop 的接入实现和实机播放需要在其项目中验证。

## 快速启动

运行开发工作台需要 Node.js 24+、pnpm 10+ 和 Python 3.11+。在项目根目录安装依赖：

```bash
python3 -m venv backend/.venv
backend/.venv/bin/python -m pip install -e ./backend
backend/.venv/bin/python -m playwright install chromium
pnpm install --frozen-lockfile
test -f .env || cp .env.example .env
```

首次自主探索通常需要兼容 OpenAI Chat Completions 工具调用的模型接口。在根目录的 `.env` 中填写自己的配置，下列值仅为占位示例。已保存的规则可以直接调用。

```dotenv
AI_BASE_URL=https://provider.example/v1
AI_API_KEY=<YOUR_API_KEY>
AI_MODEL=<YOUR_MODEL_NAME>
```

`AI_BASE_URL` 填服务基础地址，省略 `/chat/completions` 路径。修改配置后重启后端。

```bash
pnpm dev
```

按启动日志打开工作台，选择「新增站点」并填写公开站点地址与搜索词。接入完成后可搜索、查看详情和选集，也可在「脚本」面板预览或下载。后端地址加上 `/docs` 可打开 API 文档。

## 项目结构

| 路径 | 内容 |
| --- | --- |
| `backend/app/api/v1/` | FastAPI 路由与接口 |
| `backend/app/site_agent/agent/` | 站点探索、任务进度与规则验证 |
| `backend/app/site_agent/adapters/` | 脚本模板、导出与执行 |
| `backend/app/site_agent/network/`、`backend/app/site_agent/sources/` | HTTP、浏览器、媒体证据与站点协议 |
| `frontend/src/features/site-agent/` | React 工作台、站点与资源浏览、任务日志和预览 |
| `docs/` | 数据规范、接入示例与开发说明 |

运行数据和生成的适配器默认保存在 `backend/data/site-agent/`。实际环境变量、凭据、SQLite、测试文件和报告、日志、本地依赖与构建产物均由 Git 忽略。 [忽略规则](.gitignore)

## 构建与本地验证

- `pnpm build` 检查并构建前端，输出到 `frontend/dist/`。
- `pnpm dev:frontend`、`pnpm dev:backend` 可分别启动前后端。
- 本地具备测试文件时，安装 `./backend[dev]` 依赖后运行 `pnpm test`。启动前端后可用 `pnpm test:frontend` 运行浏览器回归。

## 支持范围

当前面向可公开访问的 HTTP(S) 站点，按可取得的接口或网页结构验证规则。登录、验证码、付费授权、DRM 和整集下载超出当前项目范围。媒体 URL、清单、分片和实际播放分别记录验证证据。 [运行机制与验证边界](docs/site-agent.md)

## 免责声明

- **内容来源与权利**。本项目提供站点解析、资源信息整理和脚本导出功能。解析结果中的第三方作品、页面和媒体由对应站点提供，相关权利归各权利人。
- **使用与授权**。请仅处理自己有权访问和使用的资源，遵守适用法律、源站服务条款和授权范围。保存、分享或再分发媒体前，请确认已取得相应授权。
- **结果与责任**。源站可能调整接口、撤回内容或更换媒体地址。解析结果以实际访问为准，使用者应核对资源来源与授权，并对自己的采集、使用和分发行为负责。
