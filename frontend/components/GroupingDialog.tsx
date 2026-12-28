import { AdjustmentStatus } from "./AdjustmentStatus";
import { useState, type ReactNode } from "react";
import { GitMerge, LockKeyhole, Scissors } from "lucide-react";
import type { Change, Decision, RegroupInput, Workspace } from "../lib/api";
import { fieldKey, fieldsOf, lockedHandoff, newGroups, references } from "../lib/grouping";
import { quote } from "../lib/review";
import { Modal } from "./Common";

export type Regroup = (input: RegroupInput) => Promise<boolean>;
type Props = {
  w: Workspace;
  d: Decision;
  peers: Decision[];
  merge: boolean;
  busy: boolean;
  stale?: boolean;
  regroup?: Regroup;
  split: (id: string, groups: string[][], reason?: string) => Promise<boolean>;
  error: ReactNode;
  close: () => void;
};

function FieldSources({
  w,
  d,
  change,
  chosen,
  set,
  busy,
}: {
  w: Workspace;
  d: Decision;
  change: Change;
  chosen: string[];
  set: (ids: string[]) => void;
  busy: boolean;
}) {
  const ids = references(d, change);
  if (!ids.length) return <p role="alert">没有可追溯的原话，请先核对这条建议。</p>;
  return (
    <details className="field-refs">
      <summary>
        {chosen.length
          ? "核对原话 · " + chosen.map((id) => id.replace(/@[a-f0-9]{12}$/i, "（更正）")).join("、")
          : "请为" + change.field + "选择原话"}
      </summary>
      {ids.map((id) => {
        const q = quote(w, id);
        return (
          <label className="source-quote" key={id}>
            <input
              type="checkbox"
              checked={chosen.includes(id)}
              disabled={busy || ids.length === 1}
              aria-label={change.field + " 依据 " + id}
              onChange={(e) => set(e.target.checked ? [...chosen, id] : chosen.filter((key) => key !== id))}
            />
            <span>
              <small>
                {id}　{q.source}　{q.time}
              </small>
              {q.content}
            </span>
          </label>
        );
      })}
    </details>
  );
}

export function GroupingDialog({ w, d, peers, merge, busy, stale, regroup, split, error, close }: Props) {
  const [chosen, setChosen] = useState<string[]>([]);
  const [assign, setAssign] = useState<Record<string, number>>({});
  const [links, setLinks] = useState<Record<string, string>>({});
  const [titles, setTitles] = useState<Record<string, string>>({});
  const [proof, setProof] = useState<Record<string, string[]>>({});
  const [independent, setIndependent] = useState(false);
  const [editGroups, setEditGroups] = useState(!merge);
  const [reason, setReason] = useState("");
  const [reviewed, setReviewed] = useState(w.revision);
  const sources = [d, ...peers.filter((peer) => chosen.includes(peer.id))];
  const fields = sources.flatMap(fieldsOf);
  const reminders = [
    ...new Set(sources.flatMap((s) => (s.related_decision_id ? [s.related_decision_id] : []))),
  ];
  const handoff = sources.some((s) => fieldsOf(s).includes("责任人") && fieldsOf(s).includes("截止日"));
  const locked = !!regroup && sources.some(lockedHandoff);
  const paired = handoff && (locked || !independent);
  const groups = newGroups(sources, merge, paired, assign);
  const freshGroup = Math.max(0, ...groups.map((g) => g.id)) + 1;
  const target = (id: string) => (groups.length === 1 && reminders.length === 1 ? "0" : (links[id] ?? ""));
  const ready = !merge || sources.length > 1;
  const enoughGroups = groups.length >= reminders.length;
  const showPlacement = editGroups || reminders.length > 1;
  const refs = (s: Decision, c: Change) => {
    const ids = references(s, c);
    if (ids.length <= 1) return ids;
    const selected = proof[fieldKey(s, c)]?.filter((id) => ids.includes(id));
    return selected ?? (c.evidence_ids?.length ? ids : []);
  };
  const input: RegroupInput = {
    decision_ids: sources.map((s) => s.id),
    reason: reason.trim() || undefined,
    groups: groups.map((g, i) => ({
      summary: titles[g.key]?.trim() || g.title,
      changes: g.members.map(({ d: src, change }) => ({
        field: change.field,
        evidence_ids: refs(src, change),
      })),
      related_decision_id: reminders.find((id) => target(id) === String(i)) ?? null,
    })),
  };
  const valid =
    ready &&
    !busy &&
    !stale &&
    reviewed === w.revision &&
    d.state === "pending" &&
    (merge || groups.length >= 2) &&
    fields.length === new Set(fields).size &&
    enoughGroups &&
    reminders.every((id) => input.groups.some((g) => g.related_decision_id === id)) &&
    (!regroup || input.groups.every((g) => g.changes.every((c) => c.evidence_ids.length)));
  function updateGroups(values: Record<string, number>) {
    setAssign(values);
    setLinks({});
  }
  return (
    <Modal title={merge ? "合并建议" : "分开核对"} onClose={close} blocked={busy}>
      <form
        className="adjust-form"
        onSubmit={async (e) => {
          e.preventDefault();
          if (!valid) return;
          if (regroup) {
            if (await regroup(input)) close();
          } else {
            // Older services only support a single source, with the first group inheriting the reminder.
            const ordered = groups.map((g) => g.fields);
            if (reminders.length) ordered.unshift(...ordered.splice(Number(target(reminders[0])), 1));
            if (await split(d.id, ordered, input.reason)) close();
          }
        }}
      >
        <div className="dialog-body">
          <p className="adjust-intro">
            <code>{d.task_id}</code>　{merge ? "选择要一起核对的建议" : "把同一件事的字段放在一组"}
          </p>
          <p className="adjust-hint">保存后仍需逐条确认，任务表保持不变。</p>
          {merge && (
            <fieldset className="choice-list" disabled={busy}>
              <legend className="sr-only">要合并的建议</legend>
              {[d, ...peers].map((item) => {
                const fixed = item.id === d.id;
                const checked = fixed || chosen.includes(item.id);
                const conflict = !checked && fieldsOf(item).find((f) => fields.includes(f));
                return (
                  <label key={item.id} className="adjust-choice">
                    <input
                      type="checkbox"
                      checked={checked}
                      disabled={fixed || !!conflict}
                      aria-label={item.id + " " + item.summary}
                      onChange={(e) => {
                        setChosen(
                          e.target.checked ? [...chosen, item.id] : chosen.filter((id) => id !== item.id),
                        );
                        setIndependent(false);
                        updateGroups({});
                        setTitles({});
                      }}
                    />
                    <span>
                      <b>{item.summary}</b>
                      <small>
                        {fixed ? "当前建议 · " : ""}
                        {item.id}　{fieldsOf(item).join("、")}
                        {item.related_decision_id && " · 关联 " + item.related_decision_id}
                      </small>
                      {conflict && <small className="amber">「{conflict}」有两条建议，需分别核对。</small>}
                    </span>
                  </label>
                );
              })}
            </fieldset>
          )}
          {ready && (
            <>
              {locked ? (
                <p className="bound-pair">
                  <LockKeyhole />
                  责任人和截止日来自同一条交接原话，须一起核对。
                </p>
              ) : (
                handoff &&
                showPlacement && (
                  <label className="check">
                    <input
                      type="checkbox"
                      disabled={busy}
                      checked={independent}
                      onChange={(e) => {
                        setIndependent(e.target.checked);
                        updateGroups(
                          e.target.checked && !merge ? { ...assign, 截止日: freshGroup } : assign,
                        );
                      }}
                    />
                    <span>我已核对原话，换人和改期是两件独立的事</span>
                  </label>
                )
              )}
              {merge && fields.length > 2 && !showPlacement && (
                <button className="link" type="button" disabled={busy} onClick={() => setEditGroups(true)}>
                  <Scissors />
                  按字段调整分组
                </button>
              )}
              <div className="group-fields">
                {sources.flatMap((s) =>
                  s.changes.map((c) => {
                    const group = groups.find((g) => g.fields.includes(c.field))!;
                    const bound = paired && (c.field === "责任人" || c.field === "截止日");
                    return (
                      <div className="group-field" key={fieldKey(s, c)}>
                        <div className="field-placement">
                          <span className="split-field">
                            <code>{c.field}</code>
                            <span>
                              {c.before} → <b>{c.proposed}</b>
                            </span>
                          </span>
                          {showPlacement && (
                            <select
                              aria-label={c.field + " 所属分组"}
                              value={group.id}
                              disabled={busy || (paired && c.field === "截止日")}
                              onChange={(e) =>
                                updateGroups({ ...assign, [c.field]: Number(e.target.value) })
                              }
                            >
                              {groups.map((g, i) => (
                                <option key={g.id} value={g.id}>
                                  第 {i + 1} 条
                                </option>
                              ))}
                              {group.fields.length > (bound ? 2 : 1) && (
                                <option value={freshGroup}>单独成组</option>
                              )}
                            </select>
                          )}
                        </div>
                        {regroup && (
                          <FieldSources
                            w={w}
                            d={s}
                            change={c}
                            chosen={refs(s, c)}
                            busy={busy}
                            set={(ids) => setProof({ ...proof, [fieldKey(s, c)]: ids })}
                          />
                        )}
                      </div>
                    );
                  }),
                )}
              </div>
              <div className="group-preview">
                {groups.map((g, i) => (
                  <label className="group-title" key={g.key}>
                    <span>
                      {groups.length === 1 ? "合并后" : "第 " + (i + 1) + " 条"}　
                      <b>{g.fields.join("、")}</b>
                    </span>
                    {regroup && (
                      <textarea
                        rows={1}
                        aria-label={"第 " + (i + 1) + " 条标题"}
                        disabled={busy}
                        value={titles[g.key] ?? g.title}
                        placeholder={g.title}
                        onChange={(e) => setTitles({ ...titles, [g.key]: e.target.value })}
                      />
                    )}
                  </label>
                ))}
                {!merge && groups.length < 2 && (
                  <p role="alert">{paired ? "同一次交接中的换人和改期应一起确认。" : "请至少分成两组。"}</p>
                )}
              </div>
              {!enoughGroups && (
                <p role="alert">
                  每条建议只能关联一个提醒。请为每条提醒保留一组，或先退出并解除多余的关联。
                </p>
              )}
              {enoughGroups &&
                reminders.map((id) => {
                  const old = w.decisions.find((o) => o.id === id);
                  return groups.length === 1 ? (
                    <p className="carry-hint" key={id}>
                      合并后仍关联 {id}　{old?.summary}
                    </p>
                  ) : (
                    <label key={id} className="entry split-target">
                      哪一组继续跟进旧提醒 {id}？{old && <small>{old.summary}</small>}
                      <select
                        value={target(id)}
                        disabled={busy}
                        onChange={(e) => setLinks({ ...links, [id]: e.target.value })}
                      >
                        <option value="">请选择一组</option>
                        {groups.map((g, i) => (
                          <option
                            key={g.key}
                            value={i}
                            disabled={reminders.some((rid) => rid !== id && target(rid) === String(i))}
                          >
                            第 {i + 1} 条 · {g.fields.join("、")}
                          </option>
                        ))}
                      </select>
                      <small>{!regroup && "这组会排在最前。"}若都无关，请取消并先解除关联。</small>
                    </label>
                  );
                })}
            </>
          )}
          <label className="entry">
            调整理由（可选）
            <textarea
              rows={2}
              disabled={busy}
              value={reason}
              placeholder={merge ? "为什么这些建议需要一起处理？" : "为什么要分开核对？"}
              onChange={(e) => setReason(e.target.value)}
            />
          </label>
          <AdjustmentStatus
            error={error}
            updated={reviewed !== w.revision}
            acknowledge={() => setReviewed(w.revision)}
          />
        </div>
        <div className="dialog-actions">
          <button type="button" className="secondary" disabled={busy} onClick={close}>
            取消
          </button>
          <button type="submit" className="primary" disabled={!valid}>
            {merge ? <GitMerge /> : <Scissors />}
            {busy
              ? "正在保存"
              : merge
                ? groups.length === 1
                  ? "合并为 1 条"
                  : "保存分组"
                : "拆成 " + groups.length + " 条分别核对"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
