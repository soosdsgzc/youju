import { AdjustmentStatus } from "./AdjustmentStatus";
import { useState, type ReactNode } from "react";
import { Link2, Link2Off } from "lucide-react";
import type { Decision, Workspace } from "../lib/api";
import { Modal, Quotes } from "./Common";

export type Relationship = (id: string, target: string | null, reason?: string) => Promise<boolean>;

export function ReminderDialog({
  w,
  d,
  candidates,
  busy,
  stale,
  save,
  error,
  close,
}: {
  w: Workspace;
  d: Decision;
  candidates: Decision[];
  busy: boolean;
  stale?: boolean;
  save: Relationship;
  error: ReactNode;
  close: () => void;
}) {
  const from = d.related_decision_id;
  const old = w.decisions.find((item) => item.id === from);
  const unlinkOnly = !!from && !candidates.length;
  const [choice, setTarget] = useState<string | null>();
  const target = unlinkOnly
    ? null
    : choice === null && from
      ? null
      : candidates.find((item) => item.id === choice)?.id;
  const [reason, setReason] = useState("");
  const [reviewed, setReviewed] = useState(w.revision);
  const ready =
    !busy &&
    !stale &&
    reviewed === w.revision &&
    d.state === "pending" &&
    (target === null ? !!from : candidates.some((item) => item.id === target));
  const title = unlinkOnly ? "不是同一件事" : from ? "更换提醒" : "关联提醒";
  const action = unlinkOnly
    ? "确认不是同一件事"
    : target === null
      ? "解除关联"
      : from
        ? "确认更换"
        : "确认关联";
  return (
    <Modal title={title} onClose={close} blocked={busy}>
      <form
        className="adjust-form"
        onSubmit={async (e) => {
          e.preventDefault();
          if (!ready || target === undefined) return;
          if (await save(d.id, target, reason.trim() || undefined)) close();
        }}
      >
        <div className="dialog-body">
          <p className="adjust-intro">
            <code>{d.task_id}</code>　{d.summary}
          </p>
          <p className="adjust-hint">本次只调整关联，任务表不变，旧提醒继续保留。</p>
          {from && (
            <div className="linked-before">
              <small>当前关联　{from}</small>
              <b>{old?.summary}</b>
              {old?.reason && <p>{old.reason}</p>}
            </div>
          )}
          {!unlinkOnly && (
            <fieldset className="choice-list" disabled={busy}>
              <legend>这条建议对应哪一项暂缓提醒？</legend>
              {candidates.map((item) => (
                <div key={item.id} className="reminder-option">
                  <label className="adjust-choice">
                    <input
                      type="radio"
                      name="reminder"
                      checked={target === item.id}
                      onChange={() => setTarget(item.id)}
                    />
                    <span>
                      <b>{item.summary}</b>
                      <small>
                        {item.id}　{item.reason}
                      </small>
                    </span>
                  </label>
                  {!!item.evidence_ids.length && (
                    <details className="field-refs">
                      <summary>核对原话 · {item.evidence_ids.length} 条</summary>
                      <Quotes w={w} ids={item.evidence_ids} />
                    </details>
                  )}
                </div>
              ))}
              {from && (
                <label className="adjust-choice">
                  <input
                    type="radio"
                    name="reminder"
                    checked={target === null}
                    onChange={() => setTarget(null)}
                  />
                  <span>
                    <b>不是同一件事</b>
                    <small>解除关联，单独核对这条建议</small>
                  </span>
                </label>
              )}
            </fieldset>
          )}
          {target !== undefined && (
            <p className="carry-hint" aria-live="polite">
              {target === null
                ? "解除后，确认这条建议也不会收起 " + from + "。"
                : (from ? from + " 继续单独提醒。" : "") + "之后确认这条建议时，才会收起 " + target + "。"}
            </p>
          )}
          <label className="entry">
            调整理由（可选）
            <textarea
              rows={2}
              disabled={busy}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="记录这次调整的依据"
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
          <button className="primary" type="submit" disabled={!ready}>
            {target === null ? <Link2Off /> : <Link2 />}
            {busy ? "正在保存" : action}
          </button>
        </div>
      </form>
    </Modal>
  );
}
