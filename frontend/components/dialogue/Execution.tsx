import { useEffect, useState } from "react";
import {
  ArrowRight,
  ClipboardList,
  FileSpreadsheet,
  Flag,
  MessageSquareText,
  Pause,
  Play,
} from "lucide-react";
import type { Workspace } from "../../lib/api";
import type { Stage } from "../../lib/conversation";
import { current, original, quote, recordKey } from "../../lib/review";
import { AI, Cite, Highlight, type Open, ui } from "./shared";

export const stages: Record<Stage, string> = {
  reading: "检查任务表和历史记录",
  comparing: "比对任务与聊天记录",
  validating: "校验建议与原话",
  retrying: "首轮校验未通过，正在重新核对",
  failed: "分析没有完成",
  ready: "已生成核对结果",
};
const knownStage = (stage?: Stage) =>
  stage && stage !== "failed" && stage !== "ready" ? stage : undefined;

export function activeStep(stage?: Stage) {
  switch (knownStage(stage)) {
    case "retrying":
    case "comparing":
      return 1;
    case "validating":
      return 2;
    default:
      return 0;
  }
}

function Elapsed() {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const t = performance.now();
    const loop = setInterval(() => setSeconds(Math.floor((performance.now() - t) / 1000)), 1000);
    return () => clearInterval(loop);
  }, []);
  return (
    <span className={ui("tiny")} role="timer" aria-live="off">
      已等待 {seconds >= 60 ? Math.floor(seconds / 60) + " 分 " : ""}
      {seconds % 60} 秒
    </span>
  );
}

function FileRows({ w }: { w: Workspace }) {
  return (
    <div className={ui("matchbox")}>
      <div className={ui("peek")}>
        <b>
          <FileSpreadsheet size={17} />
          {w.files.task_table.name}
        </b>
        <span>{w.tasks.length} 项任务 · 责任人、当前安排和截止日</span>
      </div>
      <div className={ui("peek")}>
        <b>
          <MessageSquareText size={17} />
          {w.files.chat?.name}
        </b>
        <span>
          {w.chats.length} 条消息 · {w.new_record_count} 条新记录
          {w.changed_records.length > 0 && " · " + w.changed_records.length + " 条同号更正"}
        </span>
      </div>
    </div>
  );
}

function SourceRow({ w, id, n, show, words = [] }: Open & { id: string; n: number; words?: string[] }) {
  const q = quote(w, id);
  return (
    <div className={ui("peek")}>
      <b>
        {q.source}
        <time>{q.time.match(/\d\d?:\d\d/)?.[0] || q.time}</time>
      </b>
      <span>
        “<Highlight text={q.content} terms={words} />”<Cite w={w} id={id} show={show} n={n} />
      </span>
    </div>
  );
}

function Match({ w, show, play }: Open & { play: boolean }) {
  const first = play ? current(w)[0] : undefined;
  const tasks = original(w);
  // During a live request only show a literal ID match, never an unvalidated suggestion.
  const message = !play ? w.chats.find((m) => m.内容.match(/[a-zA-Z]+[-_]\d+/)) : null;
  const id = message?.内容.match(/[a-zA-Z]+[-_]\d+/)?.[0];
  const task = tasks.find((t) => t.编号 === (first?.task_id || id));
  const key = first?.evidence_ids[0] || (task && message ? recordKey(w, message.编号) : undefined);
  if (!task || !key) return <FileRows w={w} />;
  return (
    <div className={ui("matchbox")}>
      <div className={ui("peek")}>
        <b>
          <FileSpreadsheet size={17} />
          任务表原值
        </b>
        <span>
          {task.编号} · {task.工作项}，{task.责任人 || "负责人未定"}，截止日{task.截止日 || "未定"}
        </span>
      </div>
      <SourceRow
        w={w}
        show={show}
        id={key}
        n={1}
        words={[task.编号, ...(first?.changes.map((c) => c.proposed) || [])]}
      />
    </div>
  );
}

function HistoryStep({ w, show, step }: Open & { step: number }) {
  const risks = w.risks.filter((r) => r.origin === "current");
  const changes = current(w);
  const title = [
    "读取任务表和聊天记录",
    changes.length ? "对照任务表和变更原话" : "核对本批消息",
    risks.length ? "核实风险所依据的原话" : "本批没有新增风险提醒",
    "核对结果已整理",
  ][step];
  return (
    <div className={ui("live")}>
      <h2>{title}</h2>
      {step === 0 ? (
        <FileRows w={w} />
      ) : step === 1 ? (
        <Match w={w} show={show} play />
      ) : step === 2 ? (
        <div className={ui("matchbox")}>
          {risks[0]?.evidence_ids.length ? (
            risks[0].evidence_ids.map((id, n) => <SourceRow key={id} id={id} n={n + 1} w={w} show={show} />)
          ) : (
            <div className={ui("peek")}>
              <b>风险提醒</b>
              <span>{risks[0]?.summary || "未列出风险，仍请对照消息核实。"}</span>
            </div>
          )}
        </div>
      ) : (
        <div className={ui("matchbox")}>
          <div className={ui("peek")}>
            <b>
              <Flag size={16} />
              风险提醒
            </b>
            <span>
              {risks.length} 处风险 · {w.actions.filter((a) => a.state === "open").length} 项跟进
            </span>
          </div>
          <div className={ui("peek")}>
            <b>
              <ClipboardList size={16} />
              变更建议
            </b>
            <span>
              当前共 {changes.length} 条，还有 {w.counts.pending} 条待确认
            </span>
          </div>
        </div>
      )}
      <p className={ui("live-note")}>
        {step === 2 && risks[0] ? risks[0].summary : "按已保存的本批资料回放，不重新分析或更改决定。"}
      </p>
    </div>
  );
}

type Props = Open & {
  play: boolean;
  paused: boolean;
  toggle: () => void;
  finish: () => void;
  step: number;
  stage?: Stage;
  restoring: boolean;
  skipModel: boolean;
};
export function Execution({
  w,
  show,
  play,
  paused,
  toggle,
  finish,
  step,
  stage,
  restoring,
  skipModel,
}: Props) {
  const live = knownStage(stage);
  return (
    <section className={ui("run")}>
      <div className={ui("byline")}>
        <AI />
        {play ? (
          <span className={ui("tiny")}>
            {paused ? "回放已暂停" : "历史回放"} · 第 {step + 1} 步
          </span>
        ) : skipModel ? null : (
          <Elapsed />
        )}
        <span className={ui("fill")} />
        <div className={ui("run-actions")}>
          {play && (
            <button className={ui("secondary sm")} onClick={toggle}>
              {paused ? (
                <>
                  <Play size={14} />
                  继续
                </>
              ) : (
                <>
                  <Pause size={14} />
                  暂停
                </>
              )}
            </button>
          )}
          <button className={ui("text")} onClick={finish}>
            {play ? (
              <>
                看结果
                <ArrowRight size={14} />
              </>
            ) : restoring ? (
              "查看执行记录"
            ) : (
              "停止等待"
            )}
          </button>
        </div>
      </div>
      {play ? (
        <HistoryStep w={w} show={show} step={step} />
      ) : (
        <div className={ui("live")}>
          <h2 role="status">
            {skipModel
              ? w.changed_records.length
                ? "正在保存暂缓决定"
                : "正在恢复已有核对记录"
              : live
                ? stages[live]
                : restoring
                  ? "正在同步上次操作"
                  : "已收到资料，正在开始核对"}
          </h2>
          {step === 1 ? <Match w={w} show={show} play={false} /> : <FileRows w={w} />}
          <p className={ui("live-note")}>
            {skipModel
              ? "本次只处理本机记录，不调用模型。"
              : step === 1
                ? "这里先显示原始资料。核实完证据后，我会把风险和待确认的变更列在这里。"
                : "你可以先提问，核对完成后我会在这里回答。"}
          </p>
        </div>
      )}
    </section>
  );
}
