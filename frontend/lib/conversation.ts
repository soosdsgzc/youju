import { z } from "zod";
import { preview, request, type Workspace } from "./api";

const answer = z.object({
  kind: z.enum(["help", "change", "follow", "reply", "report", "source", "risk"]),
  title: z.string(),
  lines: z.array(z.object({ text: z.string(), evidence_ids: z.string().array() })),
  draft: z.string(),
  focus_id: z.string().nullable().optional(),
  inherited: z.boolean().optional(),
});
const turn = z.object({
  id: z.string(),
  at: z.string(),
  revision: z.number().int().optional(),
  question: z.string(),
  answer: answer.optional(),
  answered_at: z.string().optional(),
});
const journal = z.object({
  batch_id: z.string(),
  question: z.string(),
  opening: answer.optional(),
  opening_revision: z.number().int().optional(),
  opening_at: z.string().optional(),
  steps: z.array(
    z.object({
      at: z.string(),
      stage: z.enum(["reading", "comparing", "retrying", "validating", "failed", "ready"]),
    }),
  ),
  turns: turn.array(),
  archive: preview.optional(),
});
const entry = z.object({
  workspace_id: z.string().regex(/^ws_[a-f\d]{8,32}$/),
  batch_seq: z.number().int().positive(),
  title: z.string(),
  table: z.string().optional(),
  project: z.string().optional(),
  references: z.string().array().optional(),
  has_chat: z.boolean().optional(),
  exported: z.boolean().optional(),
  pending: z.number().int().nonnegative(),
  practice: z.boolean(),
  updated_at: z.string(),
  archived: z.boolean(),
  analyzed: z.boolean(),
});
const history = z.object({ entries: entry.array(), unreadable: z.number().int().nonnegative() });
export type History = z.infer<typeof history>;
export type Thread = History["entries"][number];
export type Resume = Omit<Thread, "updated_at">;
export function threadTitle(row: Resume) {
  return (
    (row.practice ? "示例 · " : "") +
    (row.project || row.title.replace(/\.csv$/i, "")) +
    " · 第 " +
    row.batch_seq +
    " 批"
  );
}
export function threadGroup(row: Thread) {
  if (row.archived) return "archive";
  if (!row.analyzed) return "ready";
  return row.pending ? "pending" : "done";
}
export function threadStatus(row: Resume, canAnalyze: boolean) {
  if (row.archived) return "只读归档";
  if (!row.analyzed) return row.has_chat === false ? "待补聊天记录" : canAnalyze ? "待核对" : "查看原文";
  if (row.pending) return row.pending + " 条待确认";
  return row.exported ? "已生成交接文件" : "已处理";
}
export type Answer = z.infer<typeof answer>;
export type Journal = z.infer<typeof journal>;
export type Stage = Journal["steps"][number]["stage"];
type Identity = Pick<Workspace, "workspace_id" | "batch_seq">;
export const conversations = {
  list: () => request("conversations", history),
  practice: (question = "") => request("conversations/example", preview, { question }),
  read: (w: Identity, signal?: AbortSignal) =>
    request(
      "conversations/" + encodeURIComponent(w.workspace_id) + "/" + w.batch_seq,
      journal,
      undefined,
      signal,
    ),
  ask: (w: Workspace, question: string, id = crypto.randomUUID() as string, withdraw = false) =>
    request("conversations/question", journal, {
      workspace_id: w.workspace_id,
      batch_seq: w.batch_seq,
      revision: w.revision,
      turn_id: id,
      action: withdraw ? "withdraw" : "ask",
      question,
    }),
};
