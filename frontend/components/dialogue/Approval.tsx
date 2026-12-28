import { useState } from "react";
import {
  ArrowRight,
  CalendarDays,
  Check,
  CheckCheck,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  ClipboardCheck,
  ClipboardList,
  Pencil,
  TextQuote,
  Undo2,
  UserRound,
} from "lucide-react";
import type { Decision, Operation, Workspace } from "../../lib/api";
import { acceptance, current, headline, isHandoff, label, states, value } from "../../lib/review";
import { type Open, type Session, Sources, ui } from "./shared";

type EditMode = Exclude<Operation["action"], "undo">;
type Props = Open & {
  s: Pick<Session, "mode" | "problem" | "submit" | "go"> & {active?: Decision};
  choose: (id: string) => void;
  edit: (d: Decision, mode: EditMode) => void;
  finished: boolean;
};
export function titleFor(w: Workspace, d: Decision) {
  const task = w.tasks.find((t) => t.编号 === d.task_id)?.工作项 || d.task_id;
  const name = task.replace(/支持全部结果$/, "");
  if (d.state === "modified") return d.final_summary || name + " · " + label(d);
  if (isHandoff(d) && d.changes.every((c) => c.before !== value(d, c)))
    return name + "由" + headline({ ...d, final_summary: undefined }).replace("交付顺延一天", "顺延一天");
  return name + " · " + label(d);
}
export function Approval({ s, w, show, edit, choose, finished }: Props) {
  const [proof, setProof] = useState(false);
  const all = current(w);
  const d = s.active;
  const i = all.findIndex((x) => x.id === d?.id);
  const left = w.counts.pending;
  const busy = !!s.mode || !!s.problem?.refresh || !!w.write_in_progress;
  const resume = () => {
    const next = all.find((x) => x.state === "pending");
    if (next) choose(next.id);
    else show("report");
  };
  if (!d || finished)
    return (
      <article className={ui("approval done-card")}>
        <div className={ui("review-line")}>
          <span>
            <CheckCheck size={18} />
            {all.length ? all.length + " 条建议已全部处理" : "无需确认变更"}
          </span>
          {all.length > 0 && (
            <button className={ui("text small-text")} onClick={() => show("changes")}>
              逐条回看
              <ChevronRight size={14} />
            </button>
          )}
        </div>
        <p>
          {all.length
            ? "已采纳 " +
              (w.counts.confirmed + w.counts.modified) +
              " 条，暂缓 " +
              w.counts.deferred +
              " 条，否决 " +
              w.counts.rejected +
              " 条。"
            : "仍可检查跟进动作和风险提醒，原任务保留。"}
        </p>
        <div className={ui("done-actions")}>
          <button className={ui("text")} onClick={() => s.go("results")}>
            结果预览
          </button>
          <button className={ui("primary")} onClick={() => show("report")}>
            交接与汇报
            <ArrowRight size={15} />
          </button>
        </div>
      </article>
    );
  const pending = d.state === "pending";
  const confirm = () => (acceptance(d) ? edit(d, "confirm") : s.submit(d.id, { action: "confirm" }));
  const words = d.changes.flatMap((c) => [
    c.proposed,
    ...(c.field === "截止日" ? [c.proposed.split("月").at(-1)?.trim() || ""] : []),
  ]);
  const pair = isHandoff(d) && d.changes.every((c) => Math.max(c.before.length, value(d, c).length) < 14);
  return (
    <article className={ui("approval", proof && "open")} aria-label="核对任务变更">
      <div className={ui("review-line")}>
        <span>
          <ClipboardCheck size={17} />
          {pending ? "任务更新 · " + left + " 条待确认" : states[d.state]}
        </span>
        <div className={ui("pager")}>
          <button
            className={ui("icon")}
            aria-label="上一条变更"
            disabled={busy || all.length < 2}
            onClick={() => choose(all[(i + all.length - 1) % all.length].id)}
          >
            <ChevronLeft size={16} />
          </button>
          <button
            className={ui("position")}
            aria-label={"查看全部 " + all.length + " 条变更"}
            onClick={() => show("changes")}
          >
            {i + 1} / {all.length}
          </button>
          <button
            className={ui("icon")}
            aria-label="下一条变更"
            disabled={busy || all.length < 2}
            onClick={() => choose(all[(i + 1) % all.length].id)}
          >
            <ChevronRight size={16} />
          </button>
        </div>
      </div>
      <div className={ui("card-title")}>
        <h3>{titleFor(w, d)}</h3>
        <button className={ui("inline-proof")} onClick={() => setProof(!proof)} aria-expanded={proof}>
          <TextQuote size={15} />
          <span>{proof ? "收起原话" : "看原话"}</span>
          {proof ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
        </button>
      </div>
      <div className={ui("diff", pair && "pair")}>
        {d.changes.map((c) => {
          const Icon =
            c.field === "责任人" ? UserRound : c.field === "截止日" ? CalendarDays : ClipboardList;
          return (
            <div className={ui("change", d.state === "modified" && "edited")} key={c.field}>
              <span>
                <Icon size={15} />
                {c.field}
              </span>
              <div>
                <em>{c.before || "未填写"}</em>
                <ArrowRight size={15} />
                <b>{value(d, c) || "未填写"}</b>
              </div>
            </div>
          );
        })}
      </div>
      {proof && (
        <div className={ui("inline-source")}>
          <Sources w={w} ids={d.evidence_ids} terms={words} />
          <button
            className={ui("text accented detail-link")}
            onClick={() => s.go("review", d.task_id, d.id)}
          >
            逐字段核对与调整
            <ChevronRight size={14} />
          </button>
        </div>
      )}
      {d.related_decision_id && (
        <p className={ui("caution")}>
          已关联暂缓提醒 {d.related_decision_id}。
          <button className={ui("text accented")} onClick={() => s.go("review", d.task_id, d.id)}>
            查看关联
          </button>
        </p>
      )}
      {pending &&
        d.uncertain_points?.map((x) => (
          <p className={ui("caution")} key={x}>
            {x}
          </p>
        ))}
      {pending ? (
        <div className={ui("review-actions")}>
          <button className={ui("text")} onClick={() => edit(d, "modify")} disabled={busy}>
            <Pencil size={14} />
            修改
          </button>
          <button className={ui("text")} onClick={() => edit(d, "reject")} disabled={busy}>
            否决
          </button>
          <div className={ui("fill")} />
          <button className={ui("secondary")} onClick={() => edit(d, "defer")} disabled={busy}>
            暂缓
          </button>
          <button className={ui("primary")} onClick={confirm} disabled={busy}>
            <Check size={17} />
            {s.mode === "decide"
              ? "正在保存"
              : acceptance(d)
                ? "核对验收"
                : isHandoff(d)
                  ? "确认交接"
                  : "确认更新"}
          </button>
        </div>
      ) : (
        <div className={ui("taken")}>
          <span>
            {d.state === "deferred" || d.state === "rejected" ? "已保留原值" : states[d.state]}
            {d.reason ? " · " + d.reason : ""}
          </span>
          <button className={ui("text")} disabled={busy} onClick={() => s.submit(d.id, { action: "undo" })}>
            <Undo2 size={15} />
            撤销
          </button>
          <button className={ui("secondary sm")} onClick={resume}>
            {left ? "继续核对" : "查看结果"}
          </button>
        </div>
      )}
    </article>
  );
}
