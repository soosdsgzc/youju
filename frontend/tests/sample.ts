import { preview, type Decision } from "../lib/api";

export const handoff: Decision = {
  id: "K7",
  task_id: "T-3",
  state: "pending",
  origin: "current",
  summary: "交接与改期",
  reason: "负责人指示",
  evidence_ids: ["S1"],
  changes: [
    { field: "责任人", before: "甲", proposed: "林可", after: "甲", evidence_ids: ["S1"] },
    {
      field: "截止日",
      before: "4 月 9 日",
      proposed: "4 月 10 日",
      after: "4 月 9 日",
      evidence_ids: ["S1"],
    },
  ],
};
export const sample = () =>
  preview.parse({
    workspace_id: "ws_ab1234567890",
    batch_id: "ws_ab1234567890-b1",
    revision: 3,
    files: {
      task_table: { name: "任务.csv", task_count: 1 },
      chat: { name: "消息.csv", record_count: 1, duplicate_count: 0, raw_record_count: 1 },
    },
    columns: { task_table: [], chat: [] },
    tasks: [
      {
        编号: "T-3",
        工作项: "打包凭证",
        责任人: "甲",
        截止日: "4 月 9 日",
        当前安排: "进行中",
        验收条件: "可打开",
      },
    ],
    chats: [
      {
        编号: "S1",
        时间: "4 月 8 日 14:13",
        来源: "项目负责人",
        内容: "改由林可接手，截止日调整到 10 日。",
      },
    ],
    chat_duplicate_count: 0,
    seen_duplicate_count: 0,
    new_record_count: 1,
    changed_records: [],
    evidence_keys: { S1: "S1" },
    history: { has_history: false, seen_count: 0, quotes: {} },
    warnings: [],
    decisions: [handoff],
    items: [],
    risks: [],
    unchanged: [],
    counts: { pending: 1, confirmed: 0, modified: 0, rejected: 0, deferred: 0 },
    analysis: { status: "completed" },
    can_export: false,
    blocking_reasons: ["UNRESOLVED_DECISIONS"],
    exported: { available: false, snapshot_revision: null, exported_at: null },
  });
