import type { Decision, Workspace } from "../lib/api";
import { batchName } from "../lib/review";

export function AdjustmentHistory({ d }: { d: Decision }) {
  const entries = d.relationship_history ?? [];
  const reason = d.regroup_reason || d.adjustment_reason;
  return (
    <>
      {d.regroup_from?.length || reason ? (
        <p className="adjust-record">
          {d.regroup_from?.length ? "重新分组 · 来自 " + d.regroup_from.join("、") : "分组理由"}
          {reason && "　" + reason}
        </p>
      ) : null}
      {entries.length ? (
        <details className="adjust-log">
          <summary>提醒调整记录 · {entries.length} 次</summary>
          {entries.map((entry, index) => (
            <div key={entry.at + index}>
              <p>
                {
                  { link: "建立关联", unlink: "解除关联", reassign: "更换提醒", keep: "保留关联" }[
                    entry.action
                  ]
                }
                {"　"}
                {entry.from_related_decision_id ?? "未关联"} → {entry.to_related_decision_id ?? "未关联"}
              </p>
              {entry.reason && <p>{entry.reason}</p>}
              {!!entry.removed_evidence_ids?.length && (
                <p>不再引用　{entry.removed_evidence_ids.join("、")}</p>
              )}
            </div>
          ))}
        </details>
      ) : d.unlinked_reminder_id ? (
        <p className="adjust-record">
          已解除与 {d.unlinked_reminder_id} 的关联{d.unlinked_reason && " · " + d.unlinked_reason}
        </p>
      ) : d.relationship_reason ? (
        <p className="adjust-record">{d.relationship_reason}</p>
      ) : null}
    </>
  );
}

export function GroupingHistory({ w }: { w: Workspace }) {
  const records = w.regroup_records ?? w.history.regroup_records ?? [];
  if (!records.length) return null;
  return (
    <>
      <h3>分组记录 · {records.length}</h3>
      {records
        .slice()
        .reverse()
        .map((r) => (
          <details className="fold" key={r.id}>
            <summary>
              {batchName(r.batch_id)}　{r.replaced_decision_ids.join("、")} → {r.decision_ids.join("、")}
            </summary>
            {r.reason && <p>调整理由　{r.reason}</p>}
            {r.source_decisions.map((s) => (
              <p key={s.id} className="muted">
                原建议 {s.id}　{s.summary}
              </p>
            ))}
            {r.groups.map((g) => (
              <p key={g.decision_id}>
                {g.decision_id}　{g.summary}
                {g.related_decision_id && " · 分组时关联 " + g.related_decision_id}
              </p>
            ))}
          </details>
        ))}
    </>
  );
}
