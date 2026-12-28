import type { Workspace, Decision, Change, Task, Action, ActionSuggestion, AiSummary } from "./api";

export const states = {
  pending: "待处理",
  confirmed: "已确认",
  modified: "修改后确认",
  rejected: "已否决",
  deferred: "已暂缓",
};
export type View = "files" | "brief" | "findings" | "review" | "results" | "risks" | "items" | "history" | "metrics";
export function batch(w: Workspace) {
  const seq = w.batch_seq ?? Number(w.batch_id.split("-b").pop()) ?? 1;
  return "第 " + seq + " 批核对";
}
export function batchName(id?: string) {
  const m = id?.match(/-b(\d+)$/);
  return m ? "第 " + m[1] + " 批" : "历史批次";
}
export const current = (w: Workspace) => w.decisions.filter((d) => d.origin === "current");
export const pending = (w: Workspace) => current(w).filter((d) => d.state === "pending");
export const isWritten = (d: Decision) => d.state === "confirmed" || d.state === "modified";
export const isHandoff = (d: Decision) =>
  d.changes.length === 2 && ["责任人", "截止日"].every((field) => d.changes.some((c) => c.field === field));
export const value = (d: Decision, c: Change) => (isWritten(d) ? c.after : c.proposed);
export const finalTitle = (d: Decision) => d.final_summary || d.summary;
export function label(d: Decision) {
  if (isHandoff(d)) return "交接与改期";
  if (d.regroup_from?.length && d.changes.length > 2) {
    const fields = d.changes.map((c) => c.field);
    if (fields.includes("责任人") && fields.includes("截止日"))
      return fields.length === 4
        ? "交接、进展与验收条件"
        : fields.includes("当前安排")
          ? "交接与进展"
          : "交接与验收条件";
    return fields.join("、");
  }
  if (d.requires_acceptance_confirmation) return "验收结果";
  if (d.changes.length === 1 && d.changes[0].field === "当前安排") {
    const text = d.summary + d.changes[0].proposed;
    if (/自测|开发已|开发进展|开发完成/.test(text)) return "开发进展";
    if (/需求/.test(text)) return "需求进展";
    if (/核查|核实/.test(text)) return "核查进展";
  }
  return d.changes.map((c) => c.field).join("与") || "任务建议";
}

const dateParts = (s: string) => s.match(/^(\d{1,2})\s*月\s*(\d{1,2})\s*日$/);
export function headline(d: Decision) {
  if (isWritten(d) && d.final_summary) return d.final_summary.replace(/。$/, "");
  const owner = d.changes.find((c) => c.field === "责任人");
  const due = d.changes.find((c) => c.field === "截止日");
  if (isHandoff(d) && owner && due && owner.before !== value(d, owner) && due.before !== value(d, due)) {
    const before = dateParts(due.before),
      after = dateParts(value(d, due));
    const later = before && after && +after[1] === +before[1] && +after[2] - Number(before[2]) === 1;
    return value(d, owner) + "接手，" + (later ? "交付顺延一天" : "交付改至 " + value(d, due));
  }
  if (d.state === "modified") return label(d) + "已调整";
  return d.summary.replace(/。$/, "");
}

export function original(w: Workspace): Task[] {
  const base = new Map(w.tasks.map((t) => [t.编号, { ...t }]));
  for (const d of current(w).filter(isWritten)) {
    const t = base.get(d.task_id);
    if (t)
      for (const c of d.changes) {
        if (Object.hasOwn(t, c.field)) t[c.field as keyof Task] = c.before;
      }
  }
  return Array.from(base.values());
}

export function matchingTasks(tasks: Task[], query: string) {
  const key = query.trim().toLowerCase();
  return key
    ? tasks.filter((t) => [t.编号, t.工作项, t.责任人].some((value) => value.toLowerCase().includes(key)))
    : tasks;
}

export function recordKey(w: Workspace, id: string) {
  return (
    (Object.hasOwn(w.evidence_keys, id) && w.evidence_keys[id]) ||
    w.changed_records.find((r) => r.id === id)?.evidence_key ||
    id
  );
}

export type Quote = {
  id: string;
  source: string;
  time: string;
  content: string;
  batch?: string;
  missing?: boolean;
};
export function quote(w: Workspace, id: string): Quote {
  if (Object.hasOwn(w.history.quotes, id)) return { id, ...w.history.quotes[id] };
  const rec = w.chats.find((r) => recordKey(w, r.编号) === id);
  if (rec) return { id, source: rec.来源, time: rec.时间, content: rec.内容, batch: w.batch_id };
  return { id, source: "历史记录", time: "", content: "仅存摘要，未载入原话。", missing: true };
}

// 与后端 permissions.py 保持同一语义：只有肯定断言才算“已验收”类结论；
// 疑问、计划、附条件、否定、自测和客服核查都不能作为验收依据。
const ACCEPTANCE_CLAIM =
  /已验收|验收通过|通过验收|验收合格|验收完成|完成验收|验收完毕|确认验收(?!条件|标准|口径|规则|时间|范围|要求|[未不])|验收条件(?:已|均|全部)?(?:通过|合格)/;
const NEGATION =
  /未通过|不通过|没通过|未验收|尚未验收|还未验收|还没验收|没有验收|不能验收|无法验收|不同意|拒绝验收|暂不验收|暂未验收|不予验收|未合格|不合格|尚未合格|未完成验收|验收未通过|验收不合格/;
const GENERIC_NEG = /(?:尚未|还未|还没|未|没有|没|不|非|无|勿)/;
const QUESTION = /是否|能否|能不能|可不可以|吗|？|\?|有没有|是不是|何时|什么时候|对吧/;
const PLAN =
  /等|待|如果|若|假如|一旦|只要|除非|准备|计划|打算|预计|预期|争取|希望|有望|拟|将要|将会|需要|须|要求|申请|请.{0,16}确认验收|请验收|可否|能否|尚需|能通过验收|可通过验收|之后|以后|才能|才可|方可|后再|验收(?:通过|合格|完成)?前|(?:验收通过|通过验收|验收合格|验收完成|确认验收|同意验收|可以验收)后/;
const CONDITION = /如果|假如|倘若|只要|一旦|除非|若|等到|待.+后|前提是/;
function mentions(text: string, task: Task) {
  const tid = task.编号.trim();
  const idMatch =
    tid && text.includes(tid)
      ? new RegExp(
          "(?<![A-Za-z0-9_-])" + tid.replace(/[.*+?^$()|[\]\\{}]/g, "\\$&") + "(?![A-Za-z0-9_-])",
        ).test(text)
      : false;
  return idMatch || (task.工作项.trim().length >= 2 && text.includes(task.工作项.trim()));
}
function clauses(text: string, task?: Task, tasks: Task[] = []) {
  const result: string[] = [];
  for (const sentence of text.match(/[^。；;！!？?\n]+[？?]*/g) ?? []) {
    if (QUESTION.test(sentence) || CONDITION.test(sentence)) continue;
    let applies = !task;
    for (const clause of sentence.split(/[，,]+/)) {
      if (task) {
        const target = mentions(clause, task);
        const other =
          tasks.some((t) => t.编号 !== task.编号 && mentions(clause, t)) ||
          (
            clause.match(/(?<![A-Za-z0-9_-])[A-Za-z]+[-_]\d+(?:[-_][A-Za-z0-9]+)*(?![A-Za-z0-9_-])/g) ?? []
          ).some((id) => id !== task.编号);
        if (target || other) applies = target && !other;
      }
      if (applies) result.push(clause.trim());
    }
  }
  return result;
}
function positiveClause(clause: string) {
  const match = ACCEPTANCE_CLAIM.exec(clause);
  if (!match) return false;
  if (QUESTION.test(clause) || NEGATION.test(clause)) return false;
  if (GENERIC_NEG.test(clause.slice(0, match.index))) return false;
  if (PLAN.test(clause)) return false;
  return true;
}
export function hasAcceptanceClaim(text: string) {
  for (const sentence of text.match(/[^。；;！!？?\n]+[？?]*/g) ?? []) {
    if (/[,，]\s*(?:对吗|对吧|是吗|是吧|是不是|没错吧|对不对|没错吗)\s*[?？]*$/.test(sentence)) continue;
    for (const clause of sentence.split(/[，,]+/)) {
      if (CONDITION.test(clause) || QUESTION.test(clause)) break;
      if (positiveClause(clause)) return true;
    }
  }
  return false;
}
export const acceptance = (d: Decision, edits?: Record<string, string>) =>
  edits
    ? d.changes.some((c) => hasAcceptanceClaim(edits[c.field] ?? c.proposed))
    : Boolean(
        d.requires_acceptance_confirmation ||
        d.acceptance_claim ||
        d.changes.some((c) => hasAcceptanceClaim(c.proposed)),
      );

// Only shorten a duplicate title when the full proposed text is shown just below it.
export function repeatedProgressLabel(d: Decision, title: string) {
  const [change] = d.changes;
  return d.state === "pending" &&
    !d.regroup_from?.length &&
    d.changes.length === 1 &&
    change.field === "当前安排" &&
    title.length > 24 &&
    title === change.proposed.replace(/。$/, "") &&
    !acceptance(d)
    ? label(d)
    : null;
}

export const leadApproves = (q: Quote, task?: Task, tasks?: Task[]) =>
  q.source.trim() === "项目负责人" && clauses(q.content, task, tasks).some(positiveClause);

export function acceptanceProof(w: Workspace, d: Decision, edits?: Record<string, string>) {
  const task = w.tasks.find((t) => t.编号 === d.task_id);
  if (!task) return [];
  const claims = d.changes.filter((c) => hasAcceptanceClaim(edits?.[c.field] ?? c.proposed));
  const groups = claims.map((c) => (c.evidence_ids?.length ? c.evidence_ids : d.evidence_ids));
  if (!groups.length) groups.push(d.evidence_ids);
  const proofs = groups.map((ids) => ids.filter((id) => leadApproves(quote(w, id), task, w.tasks)));
  return proofs.every((ids) => ids.length) ? [...new Set(proofs.flat())] : [];
}

export const openActions = (w: Workspace): Action[] => (w.actions ?? []).filter((a) => a.state === "open");
export const openItems = (w: Workspace) => w.items.filter((i) => i.state === "open");
export const activeReminders = (w: Workspace) =>
  w.decisions.filter((d) => d.state === "deferred" && !d.resolved_by);
export const suggestions = (w: Workspace): ActionSuggestion[] => w.action_suggestions ?? [];

export function summaryOf(w: Workspace): AiSummary {
  if (w.ai_summary) return w.ai_summary;
  const ds = current(w);
  const pend = ds.filter((d) => d.state === "pending");
  const fields = Array.from(new Set(ds.flatMap((d) => d.changes.map((c) => c.field)))).sort();
  const people = Array.from(
    new Set(
      [...openActions(w).map((a) => a.owner), ...openItems(w).map((i) => i.owner || "")]
        .map((x) => x.trim())
        .filter((x) => x && x !== "未定" && x !== "未指定" && x !== "无"),
    ),
  );
  const openRisk = w.risks.filter((r) => r.origin === "current");
  const openTotal =
    openActions(w).length +
    openItems(w).length +
    openRisk.length +
    activeReminders(w).length +
    (w.deferred_corrections?.length ?? 0);
  return {
    checked_message_count: w.chats.length,
    new_record_count: w.new_record_count,
    skipped_duplicate_count: (w.chat_duplicate_count ?? 0) + w.seen_duplicate_count,
    file_duplicate_count: w.chat_duplicate_count ?? 0,
    seen_duplicate_count: w.seen_duplicate_count,
    pending_decisions: pend.length,
    decided_count: ds.length - pend.length,
    decision_count: ds.length,
    involved_fields: fields,
    followup_people: people,
    open_actions: openActions(w).length,
    open_items: openItems(w).length,
    open_risks: openRisk.length,
    active_reminders: activeReminders(w).length,
    deferred_corrections: w.deferred_corrections?.length ?? 0,
    open_followups: openTotal,
    has_change_suggestions: pend.length > 0,
    no_change_work: ds.length === 0 && pend.length === 0,
    unmentioned_task_ids: w.tasks.filter((t) => !ds.some((d) => d.task_id === t.编号)).map((t) => t.编号),
    headline:
      pend.length > 0
        ? ds.length + " 条建议待确认"
        : ds.length === 0
          ? "本批无需改表，优先看谁需要跟进什么"
          : "本批改动已处理完",
  };
}

export type Highlight = { index: number; start: number; end: number };
function span(q: Quote, field: string, text: string) {
  const s = q.content;
  if (!text || text.length > 18) return;
  const start = s.indexOf(text);
  let end = start + text.length;
  if (start !== -1 && start === s.lastIndexOf(text)) {
    if (field === "责任人" && s.slice(end, end + 2) === "接手") end += 2;
    return { start, end };
  }
  const date = dateParts(text);
  if (field === "截止日" && date) {
    const matches = [...s.matchAll(/(?:(\d{1,2})\s*月\s*)?(\d{1,2})\s*日/g)].filter(
      (m) =>
        Number(m[2]) === Number(date[2]) &&
        Number(m[1] || q.time.match(/(\d{1,2})\s*月/)?.[1]) === Number(date[1]),
    );
    if (matches.length === 1) {
      const m = matches[0];
      const prefix = s
        .slice(0, m.index)
        .match(/(?:交付日|截止日|交付时间)(?:调整到|改到|改为|调整至|改至|为)\s*$/);
      return { start: m.index - (prefix?.[0].length || 0), end: m.index + m[0].length };
    }
  }
}

export function highlights(d: Decision, quotes: Quote[], q: Quote): Highlight[] {
  const hits: Highlight[] = [];
  d.changes.forEach((c, index) => {
    const refs = c.evidence_ids?.length ? c.evidence_ids : d.evidence_ids;
    const candidates = quotes
      .filter((v) => !v.missing && refs.includes(v.id))
      .map((v) => ({ id: v.id, part: span(v, c.field, value(d, c)) }))
      .filter((v) => v.part);
    const hit = candidates[0];
    if (candidates.length === 1 && hit.id === q.id && hit.part) hits.push({ index, ...hit.part });
  });
  return hits
    .filter((a) => !hits.some((b) => a !== b && a.start < b.end && a.end > b.start))
    .sort((a, b) => a.start - b.start);
}
