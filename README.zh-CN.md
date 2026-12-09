<div align="center">

# 🤝 CoAttend

### *顶会里的 Co-Attention —— 10 秒找出你的人脉圈里谁也去了 NeurIPS*

[**English**](./README.md) · [**简体中文**](./README.zh-CN.md) · [**🌐 在线多语言主页**](https://gouqi12138.github.io/CoAttend/?lang=zh)

[![CI](https://github.com/GouQi12138/CoAttend/actions/workflows/ci.yml/badge.svg)](https://github.com/GouQi12138/CoAttend/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-38bdf8.svg)](./LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-86efac.svg)](./pyproject.toml)
[![Privacy: 100% Local](https://img.shields.io/badge/隐私安全-100%25%20纯本地运行-fde047.svg)](#隐私与合规说明)
[![NeurIPS 2026 Ready](https://img.shields.io/badge/NeurIPS-2026%20已实测-a78bfa.svg)](#快速上手)

> *“看看你领英里今天谁也在悉尼/亚特兰大/巴黎会场 —— 2 万人顶会的私人人脉侦察兵，纯本地零上传。”*

</div>

- 🎯 **「顶会偶遇外挂」**：看看你领英里今天谁也在悉尼/亚特兰大/巴黎会场 —— 2 万人逛 NeurIPS，10 秒揪出你在会场的所有领英熟人与他们在哪张 Poster（**Sydney / Atlanta / Paris / Virtual**）。
- ☕ **「别等散会才看朋友圈」**：一行命令生成你的 NeurIPS 熟人约饭/约咖啡清单，支持领英好友、Google 通讯录或任意 CSV/JSON/TXT。
- 🕵️ **「2 万人顶会的私人人脉侦察兵，纯本地零上传」**：所有人脉数据、缓存与登录凭证均留在本地机器，绝不上传第三方服务器。
- 🔍 **「官方名录 + 论文作者」双源覆盖**：
  1. **NeurIPS 官方 App 参会名录（Algolia `attendees-prod`）** —— 覆盖所有在官方 App 开启可见性的注册参会者（涵盖非作者参会嘉宾、投资人、工程师与学者）。
  2. **NeurIPS 公开接收论文库（`neurips-<year>-orals-posters.json`）** —— **免登录开箱即用**，覆盖全部 Oral / Spotlight / Poster 作者、机构与展位信息。

---

## 免安装在线服务 & 桌面单文件版

1. **🔖 第 1 步 · 浏览器一键导出领英好友（全平台适配 macOS / Windows / Linux）**：兼容 **Safari、Chrome、Edge、Arc、Brave、Firefox** —— 在领英好友页打开控制台（Mac Chrome/Edge/Arc 按 `⌘⌥J`、Mac Safari 按 `⌘⌥C`、Win/Linux 按 `Ctrl+Shift+J`）粘贴 [`docs/linkedin-helper.js`](./docs/linkedin-helper.js) 或从主页拖入书签即可自动翻页导出 `Connections.csv`（内建 Safari 专用的手动点击 `⬇ 下载 Connections.csv` 与 `📋 复制 CSV` 按钮）。
2. **🌐 第 2 步 · 纯网页版匹配器（免安装、100% 浏览器本地计算）**：打开 **[gouqi12138.github.io/CoAttend/?lang=zh](https://gouqi12138.github.io/CoAttend/?lang=zh)**，把导出的 `Connections.csv` 拖入（或直接粘贴名单），浏览器内直接加载定时更新的 **1.18 MB NeurIPS 2026 轻量索引**求交集、零上传；也可同时拖入自己的 `bundle.json` 直接跨域查官方 App 约 1.97 万名可见参会者。
3. **⬇ 进阶 · 跨平台单文件可执行程序**：在 **[GitHub Releases](https://github.com/GouQi12138/CoAttend/releases/latest)** 直接下载由 GitHub Actions 自动编译的 **Windows (`.exe`) / macOS (`arm64`) / Linux (`x64`)** 单文件版（附 `SHA256SUMS.txt`；macOS 首次运行请先执行 `chmod +x coattend-macos-arm64 && xattr -d com.apple.quarantine coattend-macos-arm64`）。

---

## 快速上手

```bash
git clone https://github.com/GouQi12138/CoAttend.git
cd CoAttend

python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -e ".[dev]"
```

### 1. 获取你的联系人列表（`Connections.csv`）

任选以下一种方式：

- **方式 A — 本机浏览器一键提取（免等待 48 小时）**：
  ```bash
  coattend fetch-linkedin --out Connections.csv
  ```
  自动调用本机已安装的 Edge 或 Chrome（使用独立本地配置目录 `.cache/linkedin-browser-profile`，已加入 `.gitignore`），在你登录自己的领英账号后以正常浏览节奏滚动好友列表，自动从 Headline 提取当前所属公司/高校并保存为 `Connections.csv`。
- **方式 B — 领英官方数据导出包（零风控风险）**：
  前往 [LinkedIn 下载您的数据](https://www.linkedin.com/mypreferences/d/download-my-data)，选择第一项 **Download larger data archive（下载完整数据包）**（领英已将 `Connections` 移入完整归档包中，通常 24–48 小时发送至邮箱），解压取出 `Connections.csv`。
- **方式 C — 任意自定义名单**：支持 Google 通讯录导出 CSV、通用 CSV（`Name, Company`）、JSON 或纯文本 TXT（每行 `姓名, 公司`）。

### 2. 立即运行（无需登录 NeurIPS —— 论文作者匹配模式）

```bash
coattend match \
  --contacts Connections.csv \
  --location sydney \
  --out output/matches.csv \
  --html output/report.html
```

- 自动下载并缓存 `neurips-2026-orals-posters.json` 至 `.cache/`（二次运行耗时 <1 秒）。
- 生成独立离线可用的**中英双语（`中文 / EN` 一键切换）交互式 HTML 报告**（`output/report.html`），支持按置信度、数据来源、会场与关键词实时筛选。

### 3. 开启 NeurIPS 官方 App 参会名录匹配（连非作者参会者一起找）

NeurIPS 官方手机 App 在登录时通过 `POST https://neurips.cc/api/mobile/request-tokens/` 获取只读 Algolia 检索密钥（服务端强制限定 `visible:true`）。

**方式 A — 一条命令直接登录获取（推荐，已在 NeurIPS 2026 实测通过）：**
```bash
coattend login-web --out bundle.json
```
*（若使用免密/邮箱链接登录，也可直接传入浏览器 `neurips.cc` 的 `--sessionid` Cookie。）*

**方式 B — 手机端抓包备用方案**（与 [`toorcn/neurips-mcp`](https://github.com/toorcn/neurips-mcp) 格式完全兼容）：
1. 用你自己控制的 HTTPS 代理（如 `mitmproxy` / Proxyman）抓取手机端官方 NeurIPS App 重新登录请求。
2. 将 `POST https://neurips.cc/api/mobile/request-tokens/` 返回的 JSON 保存为 `bundle.json`（已被 `.gitignore` 忽略）。

验证凭证可用性：
```bash
coattend check-auth --bundle bundle.json
```

运行双源联合匹配（官方 App 参会名录 + 接收论文作者）：
```bash
coattend match \
  --contacts Connections.csv \
  --bundle bundle.json \
  --out output/matches.csv \
  --html output/report.html \
  --json output/matches.json
```

---

## 同名消歧与匹配置信度机制

学术顶会的重名现象极其普遍（仅 NeurIPS 2026 就有 **1,721 个作者姓名对应多个不同 `author_id`**，单个名字最多对应 22 位不同学者）。为避免重名误报，CoAttend 采用以下机制：

- **按真实身份 `author_id` 建索引**：不把同名作者粗暴合并，保留每位作者独立的机构与论文集合。
- **姓名归一化**：自动剥离重音符号（`Félix` → `Felix`）、头衔学位（`PhD`、`Dr.`、`Prof.`）、Emoji 与括号备注；自动兼容中日韩拼音姓名正反序（`Zhang Wei` ↔ `Wei Zhang`）、连写/分词（`Weijia Chen` ↔ `Wei Jia Chen`）及中间名缩写。
- **机构别名对齐与 Headline 提取**：内置常见高校与 AI 实验室别名映射（如 `MIT`、`CMU`、`MSR` ↔ `Microsoft Research`、`FAIR` ↔ `Meta`、`Google DeepMind` ↔ `Google`），并剥离 `University`、`Research`、`AI` 等泛化词（避免 `"Stanford University"` 误匹配 `"Harvard University"`）。同时支持从领英职位描述中提取当前机构（如 `"Research Scientist @ Stanford (ex-Google)"` → `"Stanford"`）。
- **三级置信度（Confidence Tiers）**：
  - `HIGH`（高）：姓名强匹配 **且** 机构/公司吻合（或在无重名情况下同时命中 App 名录与论文作者）。
  - `MEDIUM`（中）：姓名唯一强匹配，但机构已变更或缺失（精准捕捉刚跳槽或毕业的熟人）。
  - `LOW`（低）：存在多位同名学者且无机构佐证，或仅模糊姓名近似。
- **跨源重名防串扰（Homonym Guard）**：打通 App 名录中的 `authorships` 论文 ID 与机构信息；当某一数据源已确认熟人机构，而另一数据源仅命中无关机构的同名学者时，自动剔除无关同名项。

---

## CLI 命令速查

*（安装后可直接使用 `coattend`，同时向下兼容旧命令别名 `neurips-match`。）*

| 命令 | 说明 |
|---|---|
| `coattend fetch-linkedin` | 启动本机 Edge/Chrome 导出你自己的领英好友列表至 `Connections.csv` |
| `coattend match -c <file>` | 将联系人与 NeurIPS 数据源求交集（支持 `--source`、`--location`、`--min-confidence`、`--company-filter`、`--out`、`--json`、`--html`） |
| `coattend login-web` | 使用 `neurips.cc` 账号登录并生成 `bundle.json` |
| `coattend check-auth` | 验证 `bundle.json` 或环境变量中的 Algolia 参会名录凭证 |
| `coattend sync-papers` | 预下载或强制刷新 `neurips-<year>-orals-posters.json` |

---

## 隐私与合规说明

- **仅限本人账号与通讯录**：请仅使用你本人的 NeurIPS 凭证与自己的联系人导出数据。
- **仅检索公开可见参会者**：Algolia 检索密钥由官方服务端限定 `visible:true`，选择隐藏的参会者完全不可见。
- **按需定向查询，拒绝全量爬取**：仅针对你通讯录中的姓名做小批量多路查询，内置速率限制（默认 `0.2s`）与本地断点缓存（`.cache/algolia-attendees-<year>.json`）。
- **敏感文件默认隔离**：`.env`、`bundle.json`、`Connections*.csv`、`.cache/` 与输出报告均已写入 `.gitignore`。建议在会议结束后清理本地缓存。

## 开源协议

MIT
