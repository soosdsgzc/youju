# 有据如何从原话走到交接表

群聊里同时出现三个动作。「请 18 日上线」是期望，「应该能赶上」已经形成了客户预期，「本期依然不做」才是负责人对本期范围的决定。有据把三者保存在各自的证据里，避免把销售的承诺直接写成产品排期。

## 两个入口

```mermaid
flowchart TD
    Public["公开演示 · 单文件 HTML"] --> Sample["四项任务、六条消息、已核对的建议"]
    Sample --> Browser["浏览器内确认、修改、暂缓、否决、撤销"]
    Browser --> Downloads["CSV 与 Markdown 下载"]
    Local["本机工作台 · Next.js"] --> Gate["会话检查与资料授权"]
    Gate --> API["FastAPI · 读取或新建工作区"]
    API --> Replay["体验示例 · 本地重放"]
    API --> Input["任务表、群聊、历史核对记录"]
    Input --> Analyze{"允许模型且已显式启用？"}
    Analyze -->|是| Check["校验候选项、引用和验收证据"]
    Analyze -->|否| Inspect["保留原始资料供查看"]
    Check --> Decide["按修订号提交决定"]
    Replay --> Decide
    Decide --> Export{"还有未处理建议？"}
    Export -->|有| Decide
    Export -->|无| Downloads
```

公开页只分发静态 HTML。它和本机版共用 [Approval](../frontend/components/dialogue/Approval.tsx)、[Sources](../frontend/components/dialogue/shared.tsx)、[Meter](../frontend/components/dialogue/Frame.tsx) 和[汇报整理](../frontend/lib/assistant.ts)。账号、资料接入、上传和模型请求只在本地服务里提供。

## 证据如何落到一行任务

| 环节 | 输入 | 输出与限制 |
| --- | --- | --- |
| 读表 | 六列任务表或带核对记录的七列表 | [CSV 解析](../backend/app/services/csv_io.py)检查表头、编号与字段。第七列交给[历史解析](../backend/app/services/history.py) |
| 对齐 | 任务编号与消息编号 | 重复内容按已读记录识别。同一编号内容有变更时需先核对，避免覆盖旧引用 |
| 提议 | 本地已有分析或显式启用的模型结果 | [结构与语义验证](../backend/app/services/validation.py)检查引用、任务和提议。对没有负责人依据的验收声明保留限制 |
| 决定 | 建议编号、操作、必要原因和当前修订号 | [处理决定](../backend/app/services/decisions.py)更新字段。服务端拒绝过期修订，避免另一个标签页覆盖新操作 |
| 交接 | 当前任务、决定和后续事项 | [导出器](../backend/app/services/exports.py)生成七列任务表和变更说明。撤销后需重新核对和下载 |

## 为什么 W-01 拆成两张卡

B-01 同时说明换人和改期。保留原日期只改人，会把周宁安排到错误的交付日，所以两个字段放在同一张卡。B-05 是稍后的开发进展，确认自己测过，客服尚未核实跨页总额。即使人和日期已确认，也可以保留这条进展等待核实。

演示里每次操作都按原始任务表和当前已采纳决定重新计算四行数据。先确认交接，再确认进展，最后撤销交接，开发进展仍然有效。代码见 [decide](../frontend/demo/engine.ts) 和[对应测试](../frontend/tests/demo.test.ts)。

## 第七列为什么值得保留

前六列为编号、工作项、责任人、当前安排、截止日和验收条件。第七列以 JSON 保存每项决定、字段前后值和依据编号。表级信息只写入编号最小的任务行，记录已读消息、待核实事项、风险和后续动作。保留一份完整的交接表，下一批才能区分重复消息与新增内容。

示例数据由 [build_example.py](../backend/build_example.py) 在临时目录中构建，使用项目提供的[公开任务表](../frontend/public/examples/tasks.csv)、[公开群聊](../frontend/public/examples/chat.csv)与[分析样例](../frontend/app/example/analysis.json)。构建脚本从本地版生成示例回答和表级记录。在线演示只读这些样例，实际导出的字段取自访客当次操作。

## 本地服务边界

- 账户和个人工作区按成员隔离。企业资料可按来源或批次开放。撤销权限不能收回已下载的副本。
- 本机版默认关闭真实模型。只有后端打开 `YOUJU_ENABLE_MODEL`、配置自有凭据，且当前成员获准分析时，才可用自己的资料请求模型。调用可能产生费用。
- 本地版的数据保存在运行者自己的目录，适合单机验证。应用内的成员权限无法隔离拥有操作系统文件权限的人。不要直接开放本机端口。
- 公开版的追问只匹配当前样例，不能分析陌生业务、读入私人文件、连接企业系统或代发消息。刷新会丢弃当次决定，已下载文件仍在设备上。
