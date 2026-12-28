import { useState } from "react";
import { ArrowRight, ChevronRight, CornerDownRight } from "lucide-react";
import type { Workspace } from "../lib/api";
import { excerpt, type Finding } from "../lib/assistant";
import { quote, repeatedProgressLabel } from "../lib/review";
import { Modal, Quotes } from "./Common";
import type { Navigate } from "./Navigation";

type Props = { w: Workspace; f: Finding; go?: Navigate; lead?: boolean };

function destination(f: Finding, w: Workspace) {
  const task = f.taskId ?? undefined;
  if (f.decision?.origin === "current")
    return {
      label: f.kind === "decision" ? "去核对" : "查看决定",
      open: (go: Navigate) => go("review", task, f.decision?.id),
    };
  if (f.kind === "reminder") return { label: "查看提醒", open: (go: Navigate) => go("history") };
  if (f.kind === "risk") {
    // A related action must point at the same task and the same evidence version.
    const related = w.actions.filter(
      (a) =>
        task &&
        a.task_id === task &&
        a.state === "open" &&
        a.origin === "current" &&
        a.evidence_ids.some((id) => f.evidence.includes(id)),
    );
    if (related.length === 1)
      return { label: "查看相关跟进", open: (go: Navigate) => go("items", task, related[0].id) };
    return { label: "查看风险", open: (go: Navigate) => go("risks", task, f.target) };
  }
  if (f.kind === "unchanged") return { label: "查看原值", open: (go: Navigate) => go("results", task) };
  return { label: "去跟进", open: (go: Navigate) => go("items", task, f.target) };
}

function Changes({ f }: { f: Finding }) {
  if (f.kind !== "decision" || !f.decision) return null;
  return (
    <dl className="proposals">
      {f.decision.changes.map((c) => (
        <div key={c.field} className={c.before.length > 10 ? "long-before" : undefined}>
          <dt>{c.field}</dt>
          <dd>
            <span>{c.before || "空"}</span>
            <ArrowRight aria-label="建议改为" />
            <strong>{c.proposed || "空"}</strong>
          </dd>
        </div>
      ))}
    </dl>
  );
}

export function FindingCard({ w, f, go, lead }: Props) {
  const [show, setShow] = useState(false);
  const task = w.tasks.find((t) => t.编号 === f.taskId);
  const dest = destination(f, w);
  const ids = [...new Set(f.evidence)];
  const label = f.kind === "action" || f.kind === "item" ? f.owner || "跟进人未定" : f.label;
  const judgment = f.kind === "decision" || f.kind === "risk";
  const title =
    f.kind === "decision" && f.decision ? (repeatedProgressLabel(f.decision, f.title) ?? f.title) : f.title;
  const namedRisk = lead && f.kind === "risk" && f.title.length > 26 && !!task?.工作项;
  const meta = (
    <div className="finding-meta">
      <strong>{label}</strong>
      {f.history && <span>此前未结</span>}
      {f.due && <span>{f.due}</span>}
      {f.taskId && (
        <span>
          <code>{f.taskId}</code>
          {!namedRisk && task?.工作项}
        </span>
      )}
      {(f.kind === "item" || f.kind === "action") && <span>{f.label}</span>}
    </div>
  );
  const next = f.next && (
    <p className="finding-next">
      <CornerDownRight />
      <span>
        <b>{f.kind === "risk" ? "建议" : "待核实"}</b>
        {f.next}
      </span>
    </p>
  );
  return (
    <article className={lead ? "finding spotlight" : "finding"} aria-label={label + " " + f.title}>
      {meta}
      {namedRisk ? (
        <>
          <h2>{task.工作项}</h2>
          <p className="risk-detail">{f.title}</p>
        </>
      ) : lead ? (
        <h2>{title}</h2>
      ) : (
        <h3>{title}</h3>
      )}
      <Changes f={f} />
      {lead && f.reason && <p className="finding-reason">{f.reason}</p>}
      {next}
      {lead && ids.length > 0 && (
        <button className="source-lines" onClick={() => setShow(true)} aria-label="展开引用的完整原话">
          {ids.slice(0, 2).map((id) => {
            const q = quote(w, id);
            return (
              <span key={id}>
                <b>{q.source}</b>
                <span>{q.missing ? q.content : excerpt(q.content, f)}</span>
                <ChevronRight />
              </span>
            );
          })}
        </button>
      )}
      <div className="finding-links">
        <button className="proof-link" onClick={() => setShow(true)}>
          {judgment ? "为什么这样判断？" : "查看依据"}
          {ids.length > 0 && (
            <span>
              {ids.length} 条{judgment && "依据"}
            </span>
          )}
        </button>
        {go && (
          <button className="link" onClick={() => dest.open(go)}>
            {dest.label}
            <ArrowRight />
          </button>
        )}
      </div>
      {show && (
        <Modal title="判断依据" onClose={() => setShow(false)}>
          <div className="dialog-body finding-detail">
            {meta}
            {namedRisk && <p className="finding-reason">{task.工作项}</p>}
            <h3>{title}</h3>
            <Changes f={f} />
            {f.reason && <p className="finding-reason">{f.reason}</p>}
            {next}
            {ids.length > 0 ? (
              <>
                <h4>引用记录 · {ids.length} 条</h4>
                <Quotes w={w} ids={ids} />
              </>
            ) : (
              <p className="notes">这项记录没有附带原话。</p>
            )}
          </div>
          <div className="dialog-actions">
            <button className="secondary" onClick={() => setShow(false)}>
              返回解读
            </button>
            {go && (
              <button className="primary" onClick={() => dest.open(go)}>
                {dest.label}
                <ArrowRight />
              </button>
            )}
          </div>
        </Modal>
      )}
    </article>
  );
}
