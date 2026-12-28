import { useState, type ReactNode } from "react";
import {
  Check,
  ChevronRight,
  CircleSlash,
  Clock3,
  GitMerge,
  Link2,
  Link2Off,
  Pencil,
  RotateCcw,
  Scissors,
  Table2,
  Undo2,
} from "lucide-react";
import type { Decision, Operation, Workspace } from "../lib/api";
import {
  acceptance,
  current,
  headline,
  isHandoff,
  isWritten,
  label,
  repeatedProgressLabel,
  acceptanceProof,
  states,
} from "../lib/review";
import { Heading, Modal, Quotes } from "./Common";
import { availableReminders, lockedHandoff, sameTaskSuggestions } from "../lib/grouping";
import { AdjustmentHistory } from "./AdjustmentHistory";
import { GroupingDialog, type Regroup } from "./GroupingDialog";
import { ReminderDialog, type Relationship } from "./ReminderDialog";
import { Evidence } from "./Evidence";
import { Mark, type Navigate } from "./Navigation";

type Mode = Exclude<Operation["action"], "undo">;
type Controls = {
  w: Workspace;
  d: Decision;
  busy: boolean;
  submit: (id: string, op: Operation) => Promise<boolean>;
  regroup?: Regroup;
  relationship?: Relationship;
  split: (id: string, groups: string[][], reason?: string) => Promise<boolean>;
  unlink: (id: string, reason?: string) => Promise<boolean>;
  undoMerge: (reminderId: string) => Promise<boolean>;
  error: ReactNode;
  stale?: boolean;
};
const verbs = { modify: "修改后确认", confirm: "确认验收", reject: "确认否决", defer: "确认暂缓" };

export function Edit({
  w,
  d,
  busy,
  submit,
  error,
  stale,
  mode,
  close,
}: Partial<Controls> & Pick<Controls, "w" | "d" | "busy" | "submit" | "error" | "stale"> & { mode: Mode; close: () => void }) {
  const [reason, setReason] = useState("");
  const [summary, setSummary] = useState("");
  const [checkedRevision, setCheckedRevision] = useState<number>();
  const checked = checkedRevision === w.revision;
  const [edits, setEdits] = useState(() => Object.fromEntries(d.changes.map((c) => [c.field, c.proposed])));
  const modify = mode === "modify",
    deferred = mode === "defer";
  const needs = (modify || mode === "confirm") && acceptance(d, modify ? edits : undefined);
  const proof = needs ? acceptanceProof(w, d, modify ? edits : undefined) : [];
  const allowed =
    !stale &&
    d.state === "pending" &&
    (!needs || (proof.length > 0 && checked)) &&
    (mode === "confirm" || reason.trim().length > 0) &&
    (!modify ||
      (Object.values(edits).every((s) => s.trim()) &&
        d.changes.some((c) => edits[c.field].trim() !== c.proposed)));
  const help = deferred
    ? "这条建议会留到下一批，当前表值保持不变。"
    : mode === "reject"
      ? "保留原值并记录否决原因。不会把建议写入任务表。"
      : modify
        ? "请核对整组改动，保存后一起写入任务表；结论标题以最终处理结果为准，原 AI 建议只留在对照记录。"
        : "只有同一任务的项目负责人明确验收原话可以支持写入。";
  return (
    <Modal
      title={
        modify ? "修改建议" : deferred ? "暂缓这条建议" : mode === "reject" ? "否决这条建议" : "核对验收依据"
      }
      onClose={close}
      blocked={busy}
    >
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          if (!allowed || busy) return;
          const ok = await submit(d.id, {
            action: mode,
            reason: reason.trim() || undefined,
            changes: modify
              ? Object.fromEntries(Object.entries(edits).map(([k, v]) => [k, v.trim()]))
              : undefined,
            confirm_acceptance: needs && checked,
            summary: modify ? summary.trim() || undefined : undefined,
          });
          if (ok) close();
        }}
      >
        <div className="dialog-body">
          <p>
            <code>{d.task_id}</code>　{d.summary}
          </p>
          <p className="muted">{help}</p>
          {d.related_decision_id && (
            <p className="notes">
              {deferred
                ? "本次依据和原因将并入原暂缓提醒；合并后可在本批撤销合并。"
                : mode === "reject"
                  ? "上次的提醒会保留。"
                  : "保存后同时收起上次的暂缓提醒。"}
            </p>
          )}
          {modify &&
            d.changes.map((c) => (
              <label className="entry" key={c.field}>
                {c.field}
                <small>原值　{c.before}</small>
                <textarea
                  required
                  rows={edits[c.field].length > 24 ? 3 : 1}
                  value={edits[c.field]}
                  disabled={busy}
                  onChange={(e) => {
                    setEdits({ ...edits, [c.field]: e.target.value });
                    setCheckedRevision(undefined);
                  }}
                />
              </label>
            ))}
          {mode !== "confirm" && (
            <>
              <label className="entry">
                {modify ? "修改原因" : deferred ? "暂缓原因" : "否决原因"}
                <textarea
                  placeholder={deferred ? "还需要等谁确认、核对什么？" : "写下这次决定的依据"}
                  rows={3}
                  required
                  disabled={busy}
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                />
              </label>
              {modify && (
                <label className="entry">
                  结论标题（可选）
                  <small>留空则按最终字段值生成；原 AI 建议只作为对照记录保留</small>
                  <input
                    type="text"
                    disabled={busy}
                    value={summary}
                    placeholder="例如：W-04 口径确认前暂不排期"
                    onChange={(e) => setSummary(e.target.value)}
                  />
                </label>
              )}
              {deferred && !!d.uncertain_points?.length && (
                <div className="hints">
                  <p>可选用待核实的问题</p>
                  {d.uncertain_points.map((v) => (
                    <button type="button" key={v} disabled={busy} onClick={() => setReason(v)}>
                      {v}
                    </button>
                  ))}
                </div>
              )}
            </>
          )}
          {needs && (
            <div className="approval">
              {proof.length ? (
                <>
                  <Quotes w={w} ids={proof} />
                  <label className="check">
                    <input
                      type="checkbox"
                      disabled={busy}
                      checked={checked}
                      onChange={(e) => setCheckedRevision(e.target.checked ? w.revision : undefined)}
                    />
                    我已核对同一任务的项目负责人原话，确认写入验收结果
                  </label>
                </>
              ) : (
                <p role="alert">
                  缺少项目负责人明确验收的原话。请核对这个字段引用的消息，疑问、计划和其他任务的验收都不能作为依据。可修改内容或暂缓。
                </p>
              )}
            </div>
          )}
          {error}
          {d.state !== "pending" && <p className="notes">此建议已经处理。草稿未覆盖新结果，可复制后关闭。</p>}
        </div>
        <div className="dialog-actions">
          <button type="button" disabled={busy} className="secondary" onClick={close}>
            取消
          </button>
          <button type="submit" className="primary" disabled={busy || !allowed}>
            {busy ? "正在保存" : verbs[mode]}
          </button>
        </div>
      </form>
    </Modal>
  );
}

export function Review(props: Controls & { go: Navigate }) {
  const { w, d, busy, stale, submit, go, undoMerge } = props;
  const [mode, setMode] = useState<Mode>();
  const [tools, setTools] = useState<"split" | "merge" | "reminder">();
  const modern = w.locked_field_groups !== undefined || w.regroup_records !== undefined;
  const regroup = modern ? props.regroup : undefined;
  const relationship = modern ? props.relationship : undefined;
  const peers = regroup ? sameTaskSuggestions(w, d) : [];
  const reminders = relationship ? availableReminders(w, d) : [];
  const bound = !!regroup && lockedHandoff(d);
  const canSplit = d.changes.length > (bound ? 2 : 1);
  const task = w.tasks.find((t) => t.编号 === d.task_id);
  const old = w.decisions.find((o) => o.id === d.related_decision_id);
  const ds = current(w);
  const i = ds.findIndex((o) => o.id === d.id);
  const next = ds[i + 1] ?? ds[i - 1];
  const todo = d.state === "pending";
  const handoff = isHandoff(d);
  const cause = (d.ai_reason || d.reason).replace(/。；/g, "。");
  const intent =
    bound && handoff
      ? "责任人和截止日来自同一条原话，须一起确认。"
      : handoff
        ? "责任人和截止日一起更新，验收条件不变。"
        : cause;
  const merge = (w.merges ?? []).find(
    (m) => m.reminder_id === d.related_decision_id || m.reminder_id === d.id,
  );
  const title = todo && d.regroup_from?.length ? d.summary : headline(d);
  const progressLabel = repeatedProgressLabel(d, title);
  const sub = todo ? (
    intent
  ) : (
    <span className="state-summary">
      <Mark state={d.state} />
      {states[d.state]}　{isWritten(d) ? "已写入本批任务表" : "保留原值"}
      {d.reason && d.state !== "confirmed" ? " · " + d.reason : ""}
    </span>
  );
  return (
    <>
      <Heading
        eyebrow={
          <>
            <span>
              {todo
                ? d.regroup_from?.length
                  ? "已重新分组 · 待核对"
                  : "AI 建议"
                : d.state === "modified"
                  ? "人工改写结论"
                  : "本次决定"}
            </span>
            <b>
              <code>{d.task_id}</code>
              {task?.工作项}
            </b>
          </>
        }
        title={progressLabel ? "核对" + progressLabel : title}
        sub={sub}
        tools={
          todo &&
          (canSplit || peers.length > 0 || d.related_decision_id || reminders.length > 0) && (
            <div className="review-tools" role="group" aria-label="调整建议">
              {canSplit && (
                <button
                  type="button"
                  className="quiet"
                  disabled={busy || stale}
                  onClick={() => setTools("split")}
                >
                  <Scissors />
                  分开核对
                </button>
              )}
              {peers.length > 0 && (
                <button
                  type="button"
                  className="quiet"
                  disabled={busy || stale}
                  onClick={() => setTools("merge")}
                >
                  <GitMerge />
                  合并建议
                </button>
              )}
              {(d.related_decision_id || reminders.length > 0) && (
                <button
                  type="button"
                  className="quiet"
                  disabled={busy || stale}
                  onClick={() => setTools("reminder")}
                >
                  {reminders.length ? <Link2 /> : <Link2Off />}
                  {reminders.length ? (d.related_decision_id ? "更换提醒" : "关联提醒") : "不是同一件事"}
                </button>
              )}
            </div>
          )
        }
      />
      {d.state === "modified" && (
        <div className="comparison-note">
          <span className="eyebrow">对照记录 · 原 AI 建议仅在此供核对</span>
          <p>{d.summary}</p>
          {d.changes.map((c) => (
            <p key={c.field}>
              {c.field} · AI 原建议 {c.proposed}；最终写入 {c.after}
            </p>
          ))}
        </div>
      )}
      <AdjustmentHistory d={d} />
      {old && (
        <details open className="fold old-reminder">
          <summary>
            上次暂缓 · {old.id} · {old.reason}
            {old.resolved_by ? "（已收起）" : ""}
          </summary>
          <p>{old.summary}</p>
          {!!old.reason_history?.length && (
            <p className="muted">
              原暂缓原因：{old.reason_history.filter((r) => r !== old.reason).join("；")}
            </p>
          )}
          <Quotes w={w} ids={old.evidence_ids} />
          {!old.resolved_by && (
            <p className="muted">
              确认本次改动将一并收起旧提醒。否决则保留，继续暂缓会合并依据（可在本批撤销合并）。
            </p>
          )}
          {merge && (
            <button
              type="button"
              className="secondary"
              disabled={busy || stale || !undoMerge}
              onClick={() => undoMerge(merge.reminder_id)}
            >
              <RotateCcw />
              撤销本次合并
            </button>
          )}
        </details>
      )}
      <Evidence key={JSON.stringify(d.evidence_ids)} w={w} d={d} />
      {!!d.uncertain_points?.length && (
        <div className="uncertain">
          <b>仍待核实</b>
          {d.uncertain_points.map((v) => (
            <p key={v}>{v}</p>
          ))}
        </div>
      )}
      <div className="review-actions" role="group" aria-label="核对操作">
        {todo ? (
          <>
            <button className="quiet" disabled={busy} onClick={() => setMode("reject")}>
              <CircleSlash />
              否决
            </button>
            <button className="quiet" disabled={busy} onClick={() => setMode("modify")}>
              <Pencil />
              修改
            </button>
            <button className="secondary" disabled={busy} onClick={() => setMode("defer")}>
              <Clock3 />
              暂缓
            </button>
            <button
              className="primary"
              disabled={busy || stale}
              onClick={() => (acceptance(d) ? setMode("confirm") : submit(d.id, { action: "confirm" }))}
            >
              <Check />
              {busy ? "正在保存" : handoff ? "确认交接" : acceptance(d) ? "核对验收" : "确认更新"}
            </button>
          </>
        ) : (
          <>
            <button
              className="quiet"
              disabled={busy || stale}
              onClick={() => submit(d.id, { action: "undo" })}
            >
              <Undo2 />
              撤销决定
            </button>
            <button className="secondary" onClick={() => go("results", d.task_id)}>
              结果预览
            </button>
          </>
        )}
      </div>
      {(!todo || handoff) && cause && (
        <details className="fold reasoning">
          <summary>对照记录 · AI 判断依据</summary>
          <p>{cause}</p>
          {d.state === "modified" &&
            d.changes.map((c) => (
              <p key={c.field}>
                原建议 · {c.field}　{c.proposed}
              </p>
            ))}
        </details>
      )}
      <div className="mobile-jump">
        <button className="quiet" onClick={() => go("results", d.task_id)}>
          <Table2 />
          结果预览
        </button>
        {next && (
          <button className="quiet" onClick={() => go("review", next.task_id, next.id)}>
            {ds[i + 1] ? "下一条" : "上一条"} · {label(next)}
            <ChevronRight />
          </button>
        )}
      </div>
      {mode && <Edit {...props} mode={mode} close={() => setMode(undefined)} />}
      {todo && ((tools === "split" && canSplit) || (tools === "merge" && peers.length > 0)) && (
        <GroupingDialog
          {...props}
          merge={tools === "merge"}
          peers={peers}
          regroup={regroup}
          close={() => setTools(undefined)}
        />
      )}
      {todo && tools === "reminder" && (d.related_decision_id || reminders.length > 0) && (
        <ReminderDialog
          {...props}
          candidates={reminders}
          save={relationship ?? ((id, _target, reason) => props.unlink(id, reason))}
          close={() => setTools(undefined)}
        />
      )}
    </>
  );
}
