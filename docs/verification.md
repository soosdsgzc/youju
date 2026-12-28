# 有据 · 验收记录

2026 年 12 月 28 日，使用公开版的源文件、全新工作区与虚构样例复核。测试没有调用收费模型。

## 可复现的两条路径

[打开示例](https://soosdsgzc.github.io/youju/)，分别在两次全新的会话中试以下操作。

| 检查 | 操作 | 实测结果 |
| --- | --- | --- |
| 冲突证据 | 选择「对照两条原话」，阅读 B-02 与 B-03，再起草客户回复 | 原排期保留，草稿更正此前的承诺，不向客户发送 |
| 交接与撤销 | 确认第一条交接，再撤销 | 待处理 3 → 2 → 3，原负责人和日期恢复 |
| 路径 A | 依次确认三条建议，下载七列表与 Markdown | W-01 为周宁、9 月 19 日，开发进展仍保留客服核对环节 |
| 路径 B | 第一条改为 9 月 21 日，第二条暂缓，第三条否决，分别写明原因 | 第一条写入新日期，另两条保留原值 |
| 重新读入 | 用后端 `parse_task_table` 读取两份浏览器下载的 CSV | 两份均识别 4 项任务、6 条已读记录、3 条决定和 1 处风险。路径 B 的状态依次为 modified、deferred、rejected |
| 独立本地运行 | 使用临时数据目录，启动 FastAPI 和 Next.js 构建产物，初始化管理员，再进入示例 | 首次运行要求创建账号。示例返回 3 条待处理建议，模型调用次数为 0 |

## 自动化验证

| 测试 | 结果 | 覆盖重点 |
| --- | --- | --- |
| [前端 Vitest](../frontend/tests) | 214 项通过 | 工作台、对话、状态切换、交接卡和导出 |
| [后端 pytest](../backend/tests) | 274 项通过 | 权限隔离、文件校验、决定、历史恢复和默认关闭模型 |
| [公开示例](../frontend/tests/demo.test.ts) | 计入前端测试 | 3 条建议，每条 4 种处理方式。遍历 64 种组合，检查导出与撤销 |
| 构建 | 通过 | TypeScript 类型检查、ESLint、Next.js 生产构建与 Vite 单文件构建 |

[安装和运行命令](../README.md#快速开始) · [查看工作流程图](workflow.svg)

## 如何在本机检查下载的 CSV

安装好后端依赖，在 `backend` 下执行。将最后的文件路径换成自己的示例下载位置。

```bash
.venv/bin/python - "$HOME/Downloads/有据-示例交接表.csv" <<'PY'
from pathlib import Path
import sys
from app.services.csv_io import parse_task_table

file = Path(sys.argv[1])
table = parse_task_table(file.read_bytes(), file.name, 5 * 1024 * 1024)
history = table["history"]
assert table["has_history"] and len(table["tasks"]) == 4
assert len(history["seen"]) == 6 and len(history["decisions"]) == 3
print([row["state"] for row in history["decisions"]])
PY
```

## 适用范围

本次验证针对浏览器视口、本机回环服务和公开样例。手机截图使用 390 像素宽的浏览器视口。未使用真实公司的文件、真实成员或付费模型。测试结果不能代表某个模型在新业务上的准确率。
