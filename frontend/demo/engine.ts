import analysis from "../app/example/analysis.json";
import fixture from "./example.json";
import {
  columns,
  preview,
  type Decision,
  type Operation,
  type Task,
  type Workspace,
} from "../lib/api";
import { acceptance, acceptanceProof, isWritten, states } from "../lib/review";
import { findings, reportText } from "../lib/assistant";
import type { Answer } from "../lib/conversation";

export function example(): Workspace {
  return preview.parse({
    ...analysis,
    workspace_id: "ws_000000000000",
    batch_id: "ws_000000000000-b1",
    batch_seq: 1,
    revision: 1,
    practice: true,
    files: {
      task_table: { name: "任务表.csv", task_count: analysis.tasks.length },
      chat: {
        name: "项目群聊.csv",
        record_count: analysis.chats.length,
        duplicate_count: 0,
        raw_record_count: analysis.chats.length,
      },
    },
    columns: { task_table: columns, chat: Object.keys(analysis.chats[0]) },
    chat_duplicate_count: 0,
    seen_duplicate_count: 0,
    new_record_count: analysis.chats.length,
    evidence_keys: {},
    history: { has_history: false, quotes: {}, seen_count: 0 },
    warnings: [],
    analysis: { status: "completed", calls: 0, retries: 0, duration_ms: 0 },
    can_export: false,
    blocking_reasons: ["请先处理全部建议"],
    exported: { available: false, snapshot_revision: null, exported_at: null },
  });
}

const nextState = {
  confirm: "confirmed",
  reject: "rejected",
  modify: "modified",
  defer: "deferred",
  undo: "pending",
} as const;
const invalidCell = /^[\s\u0000-\u001f\ufeff]*[=+\-@＝＋－＠]/u;

// Derive every effective row from the public input. Undoing one suggestion must
// leave other decisions on that row intact, regardless of the review order.
export function decide(
  before: Workspace,
  id: string,
  op: Operation,
): Workspace {
  const w = structuredClone(before);
  const idx = w.decisions.findIndex((d) => d.id === id);
  const d = w.decisions[idx];
  if (!d || (op.action === "undo") === (d.state === "pending"))
    throw Error("这条建议已变化，请重新核对。");
  if (op.action === "undo") {
    w.decisions[idx] = example().decisions[idx];
  } else {
    if (op.action !== "confirm" && !op.reason?.trim())
      throw Error("请写下原因。");
    if (
      (op.action === "confirm" || op.action === "modify") &&
      acceptance(d, op.changes) &&
      (!op.confirm_acceptance || !acceptanceProof(w, d, op.changes).length)
    )
      throw Error("请先核实项目负责人的验收原话。");
    d.state = nextState[op.action];
    d.reason = op.reason?.trim() || d.reason;
    if (op.action === "modify") {
      const values = d.changes.map(
        (c) => [c.field, op.changes?.[c.field]?.trim() || ""] as const,
      );
      if (values.some(([, v]) => !v || v.length > 300 || invalidCell.test(v)))
        throw Error("字段不能为空、超过 300 字或以公式符号开头。");
      d.edited = Object.fromEntries(values);
      d.final_summary =
        op.summary?.trim() || values.map(([k, v]) => k + "改为" + v).join("，");
    }
    for (const c of d.changes)
      c.after = isWritten(d) ? (d.edited?.[c.field] ?? c.proposed) : c.before;
  }
  w.tasks = structuredClone(analysis.tasks);
  w.counts = {
    pending: 0,
    confirmed: 0,
    modified: 0,
    deferred: 0,
    rejected: 0,
  };
  for (const row of w.decisions) {
    w.counts[row.state]++;
    if (!isWritten(row)) continue;
    const t = w.tasks.find((task) => task.编号 === row.task_id)!;
    for (const c of row.changes) t[c.field as keyof Task] = c.after;
  }
  w.can_export = w.counts.pending === 0;
  w.blocking_reasons = w.can_export ? [] : ["请先处理全部建议"];
  w.revision++;
  w.exported = { available: false, snapshot_revision: null, exported_at: null };
  return w;
}

function recorded(d: Decision) {
  const {
    id,
    state,
    summary,
    evidence_ids,
    changes,
    reason,
    edited,
    final_summary,
    ai_reason,
  } = d;
  return {
    id,
    state,
    summary,
    evidence_ids,
    changes,
    reason,
    edited,
    final_summary,
    ai_reason: ai_reason === reason ? undefined : ai_reason,
  };
}

export function files(w: Workspace) {
  if (w.decisions.some((d) => d.state === "pending") || !w.can_export)
    throw Error("请先处理全部建议。");
  const ids = new Set([
    "B-03",
    "B-04",
    "B-05",
    ...w.decisions
      .filter((d) => d.state === "deferred")
      .flatMap((d) => d.evidence_ids),
  ]);
  const sheet = {
    ...fixture.sheet,
    quotes: Object.fromEntries(
      Object.entries(fixture.sheet.quotes).filter(([k]) => ids.has(k)),
    ),
  };
  const carrier = [...sheet.task_ids].sort()[0];
  const rows = w.tasks.map((t) => {
    const decisions = w.decisions
      .filter((d) => d.task_id === t.编号)
      .map(recorded);
    const record = {
      v: 1,
      task_id: t.编号,
      decisions,
      sheet: t.编号 === carrier ? sheet : undefined,
    };
    return [...columns.map((k) => t[k]), JSON.stringify(record)];
  });
  const csv =
    "\ufeff" +
    [[...columns, "核对记录"], ...rows]
      .map((r) => r.map((c) => '"' + c.replaceAll('"', '""') + '"').join(","))
      .join("\r\n") +
    "\r\n";
  const note =
    [
      "# 有据 · 交接说明（公开示例）",
      reportText(w, findings(w), true),
      "## 处理记录",
      ...w.decisions.map((d) =>
        [
          "### " + d.id + " · " + d.task_id + " · " + states[d.state],
          ...d.changes.map(
            (c) => "- " + c.field + "　" + c.before + " → " + c.after,
          ),
          "依据　" + d.evidence_ids.join("、"),
          "原因　" + d.reason,
        ].join("\n\n"),
      ),
      "## 本批原话",
      ...w.chats.map(
        (c) => c.编号 + "　" + c.时间 + "　" + c.来源 + "\n\n> " + c.内容,
      ),
    ].join("\n\n") + "\n";
  return { csv, note };
}

export function query(
  w: Workspace,
  input: string,
  lastTask?: string | null,
): Answer {
  const text = input.trim();
  const match = text.match(/w[\s-]*0?([1-4])\b/i);
  const focus = match
    ? "W-0" + match[1]
    : /邀请|审批|上线|回复|承诺/.test(text)
      ? "W-02"
      : /导出|交接|周宁|自测|接手/.test(text)
        ? "W-01"
        : /共享|链接/.test(text)
          ? "W-03"
          : /费用|成本中心/.test(text)
            ? "W-04"
            : /为什么|依据|原话|这项|它|交付|负责人/.test(text)
              ? lastTask
              : undefined;
  const canned = (key: keyof typeof fixture.replies) =>
    fixture.replies[key] as Answer;
  if (/跟进|分工|待办|谁来做/.test(text) && !match) return canned("follow");
  if (/回复|怎么回|写给|更正承诺/.test(text) && focus === "W-02")
    return canned("reply");
  if (focus === "W-02" || (!focus && /风险|矛盾|冲突|18日/.test(text)))
    return canned("risk");
  const t = w.tasks.find((t) => t.编号 === focus);
  if (t) {
    const ds = w.decisions.filter((d) => d.task_id === t.编号);
    if (
      focus === "W-01" &&
      ds.every((d) => d.state === "pending") &&
      !/为什么|依据|原话|验收|自测/.test(text)
    )
      return canned("handoff");
    const notes = ds.map((d) => ({
      text: states[d.state] + " · " + (d.final_summary || d.summary),
      evidence_ids: d.evidence_ids,
    }));
    if (focus === "W-04")
      notes.push(
        ...w.items.map((i) => ({
          text: i.summary,
          evidence_ids: i.evidence_ids,
        })),
      );
    return {
      kind: "change",
      title: t.编号 + " · " + t.工作项,
      focus_id: t.编号,
      lines: [
        {
          text: "表中安排　" + [t.责任人, t.截止日, t.当前安排].join(" · "),
          evidence_ids: [],
        },
        ...notes,
      ],
      draft: "",
    };
  }
  return {
    kind: "help",
    title: "可以查这批示例里的 4 项任务",
    draft: "",
    lines: [
      {
        text: "试试问「W-01 谁接手？」「W-02 能上线吗？」或「谁要跟进？」。这里按关键词和任务编号查找，回答来自公开示例。",
        evidence_ids: [],
      },
    ],
  };
}
