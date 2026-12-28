<div align="center">

<img src="docs/logo.svg" width="76" alt="NOEMA 有据">

# 有据 · 任务核对台

**销售说「18 日应该能上线」，项目负责人却说「本期不做」。给客户的回复怎么写？**

<img src="docs/stack.svg" width="490" alt="Next.js 16 · React 19 · FastAPI · 488 tests"><br>
<sub>项目更新于 2026-12-28 20:09（北京时间）</sub>

**[核对两条原话 ↗](https://soosdsgzc.github.io/youju/)** · [工作流程](#工作流程) · [产品复盘](https://github.com/soosdsgzc/soosdsgzc/blob/main/projects/youju.md)<br>
[技术实现](#技术实现) · [快速开始](#快速开始) · [下载单文件演示](https://github.com/soosdsgzc/youju/raw/refs/heads/main/index.html)

</div>

## 操作演示

有据把群聊里的说法和原任务表放在一起。每条建议都能回到原话，每次决定都会反映在交接表里。

[打开工作台](https://soosdsgzc.github.io/youju/)，点「对照两条原话」。先判断邀请审批能否按期上线，再核对另一项任务的交接人和交付日。处理完 3 条建议后，下载任务表和变更说明。

[![对照销售与项目负责人的消息，起草更正回复，确认交接并导出七列表](docs/demo.gif)](https://soosdsgzc.github.io/youju/)

[工作台](docs/workspace.png) · [原话对照](docs/evidence.png) · [回复草稿](docs/reply.png) · [交接改期](docs/handoff.png) · [交接汇报](docs/report.png)<br>
[手机工作台](docs/mobile.png) · [手机核对原话](docs/mobile-proof.png) · [任务表 CSV](frontend/public/examples/tasks.csv) · [群聊 CSV](frontend/public/examples/chat.csv)

> 公开演示使用 4 项虚构任务、6 条消息和预存的分析结果。追问按任务编号和关键词查找示例。确认、修改、暂缓、否决、撤销和文件导出均在浏览器内执行。刷新后恢复初始状态，无需登录，不调用模型，也不会发送客户消息。

## 工作流程

![4 项任务和 6 条消息分成两路。对外承诺有冲突时先查原话，任务变更由人决定。处理完所有建议才能导出。](docs/workflow.svg)

### 哪些话能改任务表？

| 核对对象 | 原话里的差别 | 有据怎么处理 |
| --- | --- | --- |
| W-02 邀请审批 | 销售已经对外说「应该能赶上」，负责人要求纠正时间承诺 | 并排打开 B-02 和 B-03。保留原排期，生成更正草稿，等人确认后自行发送 |
| W-01 账单导出 | B-01 同时改了交接人和日期 | 把「林川 → 周宁」和「18 日 → 19 日」放到同一张卡，确认一次，一起写入 |
| W-01 开发进展 | B-05 说自测通过，跨页总额仍待客服核对 | 单独更新进展，保留核验条件。不能凭开发自测写成业务验收通过 |
| W-03 旧共享链接 | B-06 说明历史范围已核查 | 记录核查结论和依据，供下一位接手的人复查 |
| W-04 费用口径 | 一条消息同时涉及按项目查看和按成本中心查看 | 拆成两条待核实事项，避免把一个客户的需求写成所有人的结论 |

### 试着反悔一次

1. 在第一张变更卡点「看原话」，再点「确认交接」。待处理从 3 条变成 2 条。
2. 点「撤销」，检查负责人和日期是否一起恢复。点「交接汇报」，这时只能预览草稿。
3. 重新处理三条建议。也可以点「暂缓」并写明缺少哪项依据，任务表会保留原值。
4. 从「交接与汇报」下载七列 CSV 和 Markdown 说明。表格第七列「核对记录」保留决定和后续核对所需的信息，可由本地版继续读入。

## 技术实现

| 层次 | 实现与入口 | 关键约束 |
| --- | --- | --- |
| 对话与核对界面 | Next.js 16、React 19、TypeScript · [对话](frontend/components/dialogue/Conversation.tsx) · [变更卡片](frontend/components/dialogue/Approval.tsx) | 消息、原话、字段改动均可按编号回看。桌面侧栏和手机步骤条共享进度 |
| 文件和账号 | FastAPI、Pydantic · [表格解析](backend/app/services/csv_io.py) · [权限](backend/app/services/permissions.py) | 本地版按成员、来源或批次授权。先校验文件结构和编号，再进入核对 |
| 分析与验证 | [公开示例](backend/app/services/practice.py) · [模型结果校验](backend/app/services/validation.py) · [追问](backend/app/services/answers.py) | 模型默认关闭。示例使用已有结果，不能凭空补一个原话编号 |
| 决定与交接 | [决定](backend/app/services/decisions.py) · [导出](backend/app/services/exports.py) · [历史恢复](backend/app/services/history.py) | 有未处理建议时禁止导出，撤销后旧快照失效。已下载的文件需重新生成 |
| 在线演示 | [浏览器状态处理](frontend/demo/engine.ts) · [界面](frontend/demo/main.tsx) · [单文件构建](frontend/scripts/build-demo.mjs) | 与本地版共用核对卡片、原话、进度和汇报逻辑。页面不部署后端，限制网络连接 |

[看数据流与设计取舍](docs/architecture.md) · [查看验收记录](docs/verification.md) · [第三方组件许可](THIRD_PARTY_LICENSES.txt)

## 快速开始

### 直接体验

打开[在线演示](https://soosdsgzc.github.io/youju/)，或下载 [index.html](https://github.com/soosdsgzc/youju/raw/refs/heads/main/index.html) 后用浏览器打开。可问「W-01 谁接手了，哪天交付？」「W-02 有什么风险？」或「谁要跟进？」。

### 在本机运行完整工作台

以下命令适用于 macOS 或 Linux。使用 Python 3.12、Node.js 22.12 以上版本和 npm。两个端口都只监听本机。首次运行需要安装依赖。

在第一个终端启动后端。

```bash
git clone https://github.com/soosdsgzc/youju.git
cd youju/backend
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

在第二个终端进入同一个仓库，启动前端。

```bash
cd youju/frontend
npm ci
npm run build
npm run start
```

打开 [本机工作台](http://127.0.0.1:3000/)，创建自己的管理员，再点「体验示例」。仓库不提供预设账号。账户、工作区、审计和导出记录留在本机。请勿把本机服务直接映射到公网。

### 什么时候才会调用模型？

- 在线版和本地「体验示例」都可离线完成核对。示例无需模型凭据。
- 只有需要分析自己的文件时，才在后端进程显式设置 `YOUJU_ENABLE_MODEL=1`，并由自己提供 `APIEX_API_KEY`。服务地址和模型可分别通过 `APIEX_BASE_URL` 和 `APIEX_MODEL` 指定。先核实数据授权、服务方和计费规则。
- 凭据仅供本机后端使用。请勿写入客户端、提交记录或截图。不要上传账号目录、原始对话或企业资料。

## 测试与验收

从仓库根目录运行以下命令。测试使用虚构样例、临时目录和模拟模型。

```bash
(cd backend && .venv/bin/python -m pytest -q)
(cd frontend && npm run test -- --run && npm run typecheck && npm run lint)
```

如需从公开样例重新构建单文件演示，先运行 `(cd backend && .venv/bin/python build_example.py)`，再运行 `(cd frontend && npm run demo)`。项目根目录的 `index.html` 会随之更新。

本次通过 **274 项后端测试、214 项前端测试**。另用浏览器实际下载交接表，交给本地版读取，核对了 4 项任务、6 条已读消息和 3 条决定。详见[验证方法和适用范围](docs/verification.md)。
