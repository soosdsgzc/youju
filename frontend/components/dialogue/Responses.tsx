import { ArrowRight, ChevronRight, CircleCheck, MessageSquareText, TextQuote } from "lucide-react";
import type { Answer, Journal } from "../../lib/conversation";
import type { Workspace } from "../../lib/api";
import { customerReply, findings } from "../../lib/assistant";
import { current, quote } from "../../lib/review";
import { AI, Cite, CopyText, type Open, type Session, type Show, ui } from "./shared";

export function riskTitle(w: Workspace, risk: Workspace["risks"][number]) {
  const row = w.tasks.find((t) => t.编号 === risk.task_id);
  const name = row?.工作项.replace(/(邀请)新成员前增加(审批)/, "$1$2") || risk.task_id;
  if (
    name &&
    /上线|排期|时间承诺|交付时间/.test(risk.summary) &&
    /不一致|冲突|分歧|纠正|矛盾|更正/.test(risk.summary)
  ) {
    return name + (/上线/.test(risk.summary) ? "的上线时间有冲突" : "的排期需要核实");
  }
  return name ? name + "需要留意" : "有一处风险需要核实";
}

export function Risk({ w, show, risk }: Open & { risk: Workspace["risks"][number] }) {
  const ids = risk.evidence_ids,
    sources = ids.map((id) => quote(w, id));
  const sales = sources.find((s) => s.source === "销售" && /应该能赶上/.test(s.content));
  const owner = sources.find(
    (s) =>
      s.source === "项目负责人" &&
      /本期(依然|仍然|仍)?不做/.test(s.content) &&
      s.content.includes("请销售纠正"),
  );
  const date = sales?.content.match(/((?:\d{1,2}\s*月\s*)?\d{1,2}\s*日)\s*上线/);
  // Only phrase a date as a promise when both pieces of the discrepancy are present.
  const conflict =
    ids.length === 2 &&
    sales &&
    owner &&
    date &&
    sales.content.includes("跟他们说") &&
    /承诺|上线/.test(risk.summary);
  return (
    <>
      <div className={ui("answer")}>
        <h2>{riskTitle(w, risk)}</h2>
        <p>
          {conflict ? (
            <>
              销售告诉客户{" "}
              <span className={ui("anchor")}>
                <b>{date[1]}应该能上线</b>
                <Cite w={w} show={show} id={sales.id} n={ids.indexOf(sales.id) + 1} />
              </span>
              ，但项目负责人说
              <span className={ui("anchor")}>
                <b>本期不做</b>
                <Cite w={w} show={show} id={owner.id} n={ids.indexOf(owner.id) + 1} />
              </span>
              。请销售先更正承诺，等排期确认后再给日期。
            </>
          ) : (
            <>
              {risk.summary}
              {ids.map((id, n) => (
                <Cite key={id} id={id} w={w} n={n + 1} show={show} />
              ))}
              {risk.next_action && !risk.summary.includes(risk.next_action) && (
                <>建议{risk.next_action.replace(/。$/, "")}。</>
              )}
            </>
          )}
        </p>
      </div>
      {ids.length > 0 && (
        <div className={ui("references")}>
          <button className={ui("text accented")} onClick={() => show("evidence", ids)}>
            <TextQuote size={16} />
            {ids.length === 2 ? "对照两条原话" : "查看原话"}
            <ChevronRight size={14} />
          </button>
        </div>
      )}
    </>
  );
}

export function Reply({
  w,
  show,
  reply,
  ask,
  compact = false,
  revision,
  answeredAt,
}: Open & {
  reply: Answer;
  ask?: (q: string) => void;
  compact?: boolean;
  revision?: number;
  answeredAt?: string;
}) {
  const frozen =
    !!ask &&
    (revision == null ? !!w.activity?.length : revision < w.revision) &&
    !["source", "help"].includes(reply.kind);
  const at = answeredAt ? new Date(answeredAt) : undefined;
  const time =
    at && Number.isFinite(at.valueOf())
      ? at.toLocaleString("zh-CN", {
          month: "numeric",
          day: "numeric",
          hour: "2-digit",
          minute: "2-digit",
          hour12: false,
        })
      : "";
  const refs = Array.from(new Set(reply.lines.flatMap((line) => line.evidence_ids)));
  const prompt = reply.kind === "follow" ? customerReply(w, reply.focus_id) : undefined;
  const focus = reply.inherited && w.tasks.find((t) => t.编号 === reply.focus_id);
  return (
    <>
      <div className={ui("answer", compact && "compact")}>
        {frozen && (
          <div className={ui("answer-stamp")}>
            <span>{time ? time + " 的回答" : "当时的回答"} · 此后有新操作</span>
            {ask && reply.kind === "change" && reply.focus_id && (
              <button
                className={ui("text accented")}
                onClick={() => ask(reply.focus_id + " 现在有哪些变更？")}
              >
                查看当前安排
                <ArrowRight size={13} />
              </button>
            )}
          </div>
        )}
        {focus && (
          <div className={ui("answer-focus")}>
            接着看 {focus.编号} · {focus.工作项}
          </div>
        )}
        <h2>{reply.title}</h2>
        {reply.kind === "reply" && <p className={ui("draft")}>{reply.draft}</p>}
        {reply.lines.map((line, i) => (
          <p key={i} className={ui(reply.kind === "reply" && "internal")}>
            {line.text}
            {line.evidence_ids.map((id) => (
              <Cite key={id} w={w} id={id} n={refs.indexOf(id) + 1} show={show} />
            ))}
          </p>
        ))}
      </div>
      {reply.draft && (
        <div className={ui("draft-actions")}>
          <CopyText text={reply.draft}>{frozen ? "复制当时的草稿" : "复制草稿"}</CopyText>
          {reply.kind === "report" && ask ? (
            <button className={ui("text accented")} onClick={() => show("report")}>
              查看最新汇报
              <ArrowRight size={14} />
            </button>
          ) : (
            <small>仅复制，由你决定是否发送</small>
          )}
        </div>
      )}
      {ask && prompt && (
        <button className={ui("text accented")} onClick={() => ask(prompt)}>
          <MessageSquareText size={15} />
          帮我写一段回复
          <ArrowRight size={14} />
        </button>
      )}
      {ask && reply.kind === "change" && (
        <button className={ui("text accented")} onClick={() => show("changes")}>
          核对变更
          <ChevronRight size={14} />
        </button>
      )}
    </>
  );
}
export function Overview({ w, show }: Open) {
  const risk = w.risks.find((r) => r.origin === "current");
  if (risk) return <Risk w={w} show={show} risk={risk} />;
  const data = findings(w);
  const count = current(w).length;
  const lead = data.followups[0] ?? data.unchanged[0];
  const noModel = w.analysis?.status === "skipped";
  const title = noModel
    ? "沿用已有核对记录"
    : count
      ? "找到 " + count + " 条任务更新"
      : lead
        ? "任务表无需改动，还有事项要跟进"
        : "这批消息没有提出新的改表建议";
  return (
    <div className={ui("answer")}>
      <h2>{title}</h2>
      <p>
        {noModel ? "本次没有调用模型。" : null}
        {lead ? (
          <>
            {lead.title}
            {lead.evidence.map((id, i) => (
              <Cite key={id} id={id} n={i + 1} show={show} w={w} />
            ))}
          </>
        ) : w.counts.pending ? (
          "请对照原话，确认后再写入任务表。"
        ) : (
          "可以查看核对记录，或生成交接文件。"
        )}
      </p>
      {data.followups.length > 0 && (
        <button className={ui("text accented")} onClick={() => show("tools")}>
          查看跟进与线索
          <ChevronRight size={14} />
        </button>
      )}
    </div>
  );
}

export function First({
  s,
  w,
  show,
  journal,
  ask,
}: {
  s: Pick<Session, "problem">;
  w: Workspace;
  show: Show;
  journal?: Journal;
  ask: (q: string) => void;
}) {
  const deferred = w.deferred_corrections.filter((x) => x.origin === "current").length;
  const label =
    w.analysis?.status === "skipped"
      ? (deferred ? "已暂缓 " + deferred + " 条更正" : "沿用已有核对记录") + "，本批未调用模型"
      : "已核对 " + w.tasks.length + " 项任务、" + w.chats.length + " 条消息";
  return (
    <section className={ui("first")}>
      <div className={ui("byline")}>
        <AI />
        <button
          className={ui("activity")}
          onClick={() => show("record")}
          aria-label={label + "，查看执行记录"}
        >
          <CircleCheck size={15} />
          <span>{label}</span>
          <ChevronRight size={14} />
        </button>
      </div>
      {journal?.opening ? (
        <Reply
          w={w}
          show={show}
          reply={journal.opening}
          ask={ask}
          revision={journal.opening_revision}
          answeredAt={journal.opening_at ?? journal.steps.find((s) => s.stage === "ready")?.at}
        />
      ) : (
        <Overview w={w} show={show} />
      )}
      {journal?.opening &&
        w.risks.some((r) => r.origin === "current") &&
        journal.opening.kind !== "risk" && (
          <button className={ui("text accented")} onClick={() => show("risks")}>
            另有风险需要核实
            <ChevronRight size={14} />
          </button>
        )}
      {s.problem?.refresh && <small>当前显示上次保存的结果</small>}
    </section>
  );
}
