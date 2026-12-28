import type { Change, Decision, Workspace } from "./api";
import { pending } from "./review";

export const fieldsOf = (d: Decision) => d.changes.map((c) => c.field);
export const references = (d: Decision, change: Change) =>
  Array.from(new Set(change.evidence_ids?.length ? change.evidence_ids : d.evidence_ids));

export function sameTaskSuggestions(w: Workspace, d: Decision) {
  return pending(w).filter((other) => other.id !== d.id && other.task_id === d.task_id);
}

export function availableReminders(w: Workspace, d: Decision) {
  const occupied = new Set(pending(w).map((other) => other.related_decision_id));
  return w.decisions.filter(
    (old) =>
      old.origin === "history" &&
      old.state === "deferred" &&
      !old.resolved_by &&
      old.task_id === d.task_id &&
      old.id !== d.id &&
      old.id !== d.related_decision_id &&
      !occupied.has(old.id),
  );
}

// The server's pairs are workspace-wide. Only bind fields sharing a quote in this source.
export function lockedHandoff(d: Decision) {
  const owner = d.changes.find((c) => c.field === "责任人");
  const due = d.changes.find((c) => c.field === "截止日");
  if (!owner || !due) return false;
  const ids = new Set(references(d, owner));
  return references(d, due).some((id) => ids.has(id));
}

export const fieldKey = (d: Decision, change: Change) => JSON.stringify([d.id, change.field]);
export const groupKey = (fields: string[]) => JSON.stringify(fields);

export function newGroups(
  sources: Decision[],
  merge: boolean,
  paired: boolean,
  assign: Record<string, number>,
) {
  const rows = sources.flatMap((d) => d.changes.map((change) => ({ d, change })));
  const keys = rows.map(({ change }, index) => {
    const name = paired && change.field === "截止日" ? "责任人" : change.field;
    return (
      assign[name] ??
      (merge ? 0 : name !== change.field ? rows.findIndex((r) => r.change.field === name) : index)
    );
  });
  const ids = Array.from(new Set(keys)).sort((a, b) => a - b);
  return ids.map((id) => {
    const members = rows.filter((_, i) => keys[i] === id);
    const fields = members.map(({ change }) => change.field);
    const title =
      merge && members.length === rows.length
        ? [...new Set(sources.map((s) => s.summary.replace(/。$/, "")))].join(" · ")
        : members.map(({ change }) => change.field + "改为“" + change.proposed + "”").join("，");
    return { id, fields, members, title, key: groupKey(fields) };
  });
}
