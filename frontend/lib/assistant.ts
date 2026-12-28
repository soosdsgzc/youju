import type { Decision, Workspace } from "./api";
import {
  activeReminders,
  batch,
  current,
  headline,
  isWritten,
  openActions,
  openItems,
  pending,
  states,
} from "./review";

// A shortcut on an older answer must still refer to the same task.
export function customerReply(w: Workspace, task?: string | null) {
  const risks = w.risks.filter(
    (r) =>
      r.origin === "current" &&
      (!task || r.task_id === task) &&
      /客户|对外|销售|承诺/.test(r.summary + (r.next_action ?? "")),
  );
  if (risks.length !== 1) return;
  const id = risks[0].task_id;
  return (id ? id + "，" : "整批资料，") + "帮我回复客户";
}

export type Finding = {
  kind: "risk" | "decision" | "action" | "item" | "reminder" | "correction" | "unchanged";
  key: string;
  label: string;
  title: string;
  taskId?: string | null;
  evidence: string[];
  reason?: string;
  next?: string;
  owner?: string;
  due?: string;
  history?: boolean;
  decision?: Decision;
  target?: string;
};

// Model reasons can paraphrase their source. Reserve the exact wording for Quotes.
const explanation = (text: string) => text.replace(/^([^\s，。：:]{1,18})原话[：:]\s*/u, "据$1的消息，");

function decisionFinding(d: Decision): Finding {
  return {
    key: "decision-" + d.id,
    kind: "decision",
    label: d.regroup_from?.length ? "已重新分组" : "待确认",
    title: d.regroup_from?.length ? d.summary : headline(d),
    taskId: d.task_id,
    reason: explanation(d.ai_reason || d.reason),
    next: d.uncertain_points?.join(" "),
    evidence: d.evidence_ids,
    decision: d,
  };
}

const assigned = (value?: string) =>
  value?.trim() && !["未定", "未指定", "无"].includes(value.trim()) ? value.trim() : undefined;

// Select a verbatim sentence for the short preview. Never splice clauses, infer
// dates, or rewrite a speaker's wording. Full, versioned quotes remain available.
export function excerpt(content: string, finding: Finding) {
  const sentences = content
    .slice(0, 6000)
    .split(/(?<=[。？！!?])|[\r\n]+/u)
    .filter((s) => s.trim());
  if (sentences.length < 2) return content;
  const target = [finding.title, finding.next, finding.reason].filter(Boolean).join("\n").slice(0, 1200);
  const phrases = new Set<string>();
  for (let i = 0; i + 3 <= target.length; i++) {
    const phrase = target.slice(i, i + 3);
    if (/^[\p{L}\p{N} ]{3}$/u.test(phrase)) phrases.add(phrase);
  }
  let best = sentences[0],
    score = 0;
  for (const sentence of sentences) {
    const hits = new Set<string>();
    for (let i = 0; i + 3 <= sentence.length; i++) {
      const token = sentence.slice(i, i + 3);
      if (phrases.has(token)) hits.add(token);
    }
    if (hits.size > score) {
      score = hits.size;
      best = sentence;
    }
  }
  return score && best.length >= 6 && best.length < 6000 ? best : content;
}

// Only prioritize the categories. Preserve the model's order within each category.
export function findings(w: Workspace) {
  const risks = w.risks
    .filter((r) => r.origin === "current")
    .map<Finding>((r) => ({
      kind: "risk",
      key: "risk-" + r.id,
      label: "风险提醒",
      taskId: r.task_id,
      title: r.summary,
      next: r.next_action,
      evidence: r.evidence_ids,
      target: r.id,
    }));
  const changes = pending(w).map(decisionFinding);
  const followups: Finding[] = [
    ...openActions(w).map<Finding>((a) => ({
      kind: "action",
      key: "action-" + a.id,
      label: "跟进动作",
      taskId: a.task_id,
      title: a.summary,
      owner: assigned(a.owner),
      due: assigned(a.due),
      reason: explanation(a.reason || ""),
      evidence: a.evidence_ids,
      history: a.origin === "history",
      target: a.id,
    })),
    ...openItems(w).map<Finding>((i) => ({
      kind: "item",
      key: "item-" + i.id,
      label: i.kind === "to_create" ? "待建任务" : "待核实",
      title: i.summary,
      owner: assigned(i.owner),
      due: assigned(i.due),
      reason: explanation(i.reason || ""),
      next: i.questions?.join(" "),
      evidence: i.evidence_ids,
      history: i.origin === "history",
      target: i.id,
    })),
    ...activeReminders(w).map<Finding>((d) => ({
      kind: "reminder",
      key: "reminder-" + d.id,
      label: "暂缓提醒",
      taskId: d.task_id,
      title: d.summary,
      reason: d.reason,
      evidence: d.evidence_ids,
      history: d.origin === "history",
      decision: d,
    })),
    ...(w.deferred_corrections ?? []).map<Finding>((c, i) => ({
      kind: "correction",
      key: "correction-" + c.evidence_key,
      label: "暂缓更正",
      title: "记录 " + c.record_id + " 的更正尚未采用",
      reason: c.reason,
      evidence: [c.evidence_key],
      target: "correction-" + i,
      history: c.origin === "history",
    })),
  ];
  followups.sort(
    (a, b) => Number(!!a.history) - Number(!!b.history) || Number(!!b.owner) - Number(!!a.owner),
  );
  const unchanged = [
    ...w.unchanged
      .filter((u) => u.origin === "current")
      .map<Finding>((u, i) => ({
        kind: "unchanged",
        key: "kept-" + i,
        label: "AI 建议保留",
        taskId: u.task_id,
        title: explanation(u.reason),
        evidence: u.evidence_ids,
      })),
    ...current(w)
      .filter((d) => d.state === "rejected" || (d.state === "deferred" && !d.resolved_by))
      .map<Finding>((d) => ({
        kind: "unchanged",
        key: "kept-decision-" + d.id,
        label: "你的决定 · " + states[d.state],
        taskId: d.task_id,
        title: d.reason || "按你的决定保留原值",
        evidence: d.evidence_ids,
        decision: d,
      })),
  ];
  return { risks, changes, followups, unchanged };
}

export type Findings = ReturnType<typeof findings>;

export function reportSections(w: Workspace, data: Findings, example = false) {
  const title = example ? "项目进展汇报（示例）" : "项目进展汇报 · " + batch(w);
  const sections: { heading: string; rows: string[] }[] = [];
  const section = (title: string, rows: string[]) => {
    if (rows.length) sections.push({ heading: title, rows });
  };
  const asTask = (f: Finding) => (f.taskId ? f.taskId + "　" : "") + f.title;
  const written = current(w).filter(isWritten);
  const fields = (d: Decision, confirmed: boolean) =>
    d.task_id + "　" + d.changes.map((c) => c.field + " " + (confirmed ? c.after : c.proposed)).join("，");
  section(
    "已确认写入",
    written.map((d) => fields(d, true)),
  );
  section(
    "本批风险",
    data.risks.map((r) => asTask(r) + (r.next ? "\n  建议跟进　" + r.next : "")),
  );
  section(
    "待确认 · 尚未写入",
    pending(w).map((d) => fields(d, false)),
  );
  const carried = data.followups.filter((f) => f.history);
  section(
    "本批待跟进",
    data.followups
      .filter((f) => !f.history && f.kind !== "reminder")
      .map(
        (f) =>
          (f.owner && f.title.startsWith(f.owner) ? "" : (f.owner || f.label) + "　") +
          asTask(f) +
          (f.due ? "（" + f.due + "）" : ""),
      ),
  );
  section(
    "已暂缓 · 保留原值",
    data.followups
      .filter((f) => !f.history && f.kind === "reminder")
      .map((f) => asTask(f) + (f.reason ? "\n  暂缓原因　" + f.reason : "")),
  );
  section(
    "保留原值",
    data.unchanged.filter((f) => f.decision?.state !== "deferred").map((f) => f.label + "　" + asTask(f)),
  );
  const note = carried.length
    ? "另有 " + carried.length + " 项此前未结，请在跟进清单查看。"
    : !sections.length
      ? "本批没有改表建议或待跟进事项。"
      : "";
  return { title, sections, note };
}

export function reportText(w: Workspace, data: Findings, example = false) {
  const { title, sections, note } = reportSections(w, data, example);
  return [title, ...sections.map((s) => [s.heading, ...s.rows.map((row) => "• " + row)].join("\n")), note]
    .filter(Boolean)
    .join("\n\n");
}
