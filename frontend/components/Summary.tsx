"use client";

import { useState } from "react";
import { ArrowRight, Check, Copy, Search } from "lucide-react";
import type { Workspace } from "../lib/api";
import { findings, reportSections, reportText, type Findings } from "../lib/assistant";
import { matchingTasks, summaryOf } from "../lib/review";
import { Modal, Pages } from "./Common";
import { FindingCard } from "./FindingCard";
import type { Navigate } from "./Navigation";

const questions = {
  priority: "先处理什么？",
  risks: "有哪些风险？",
  followups: "谁要跟进？",
  unchanged: "为什么没改？",
};
export type BriefPosition = {
  batch: string;
  question: keyof typeof questions;
  owner?: string | null;
};
type Props = {
  w: Workspace;
  go?: Navigate;
  busy?: boolean;
  position?: BriefPosition;
  onPosition?: (position: BriefPosition) => void;
};

function Report({
  w,
  data,
  example,
  close,
}: {
  w: Workspace;
  data: Findings;
  example: boolean;
  close: () => void;
}) {
  const { title, sections, note } = reportSections(w, data, example);
  const [status, setStatus] = useState<"idle" | "success" | "failed">("idle");
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(reportText(w, data, example));
      setStatus("success");
    } catch {
      setStatus("failed");
    }
  };
  return (
    <Modal title="进展汇报" onClose={close}>
      <div className="dialog-body report-body">
        <p>根据{example ? "示例" : "本批"}分析与当前决定整理。复制前请核对内容和接收范围。</p>
        <article className="report-preview" aria-label="汇报正文" tabIndex={0}>
          <h3>{title}</h3>
          {sections.map(({ heading, rows }) => (
            <section key={heading}>
              <h4>{heading}</h4>
              <ul>
                {rows.map((row, i) => (
                  <li key={i}>{row}</li>
                ))}
              </ul>
            </section>
          ))}
          {note && <p>{note}</p>}
        </article>
        <p role="status">
          {status === "failed"
            ? "浏览器未允许复制，请选中上方文字手动复制。"
            : status === "success"
              ? "已复制到剪贴板。"
              : "仅在本机整理，不会自动发送。"}
        </p>
      </div>
      <div className="dialog-actions">
        <button className="secondary" onClick={close}>
          返回
        </button>
        <button className="primary" onClick={copy}>
          {status === "success" ? <Check /> : <Copy />}复制汇报
        </button>
      </div>
    </Modal>
  );
}

function Statistics({ w }: { w: Workspace }) {
  const s = summaryOf(w);
  return (
    <details className="analysis-stats">
      <summary>本批分析明细</summary>
      <div className="summary-stats">
        <div className="summary-stat">
          <span>核对消息</span>
          <b className="quantity">
            {s.checked_message_count} <small>条</small>
          </b>
        </div>
        <div className={"summary-stat " + (s.pending_decisions ? "hot" : "")}>
          <span>待确认决定</span>
          <b className="quantity">
            {s.pending_decisions} <small>条</small>
          </b>
        </div>
        <div className="summary-stat wide">
          <span>涉及字段</span>
          <b>{s.involved_fields.length ? s.involved_fields.join("、") : "无"}</b>
        </div>
        <div className="summary-stat wide">
          <span>跟进人</span>
          <b>{s.followup_people.length ? s.followup_people.join("、") : "未指定"}</b>
        </div>
        <div className="summary-stat">
          <span>未结事项</span>
          <b className="quantity">
            {s.open_followups} <small>项</small>
          </b>
        </div>
        <div className="summary-stat">
          <span>已跳过重复</span>
          <b className="quantity">
            {s.skipped_duplicate_count} <small>条</small>
          </b>
        </div>
      </div>

      <p className="muted">
        {w.analysis?.status === "skipped" ? "本批未调用模型" : w.analysis?.model}
        {w.analysis?.status === "completed" &&
          w.analysis?.duration_ms != null &&
          " · 用时 " + (w.analysis.duration_ms / 1000).toFixed(1) + " 秒"}
      </p>
    </details>
  );
}

function Unmentioned({ w, go, ids }: Props & { ids: string[] }) {
  const [query, setQuery] = useState("");
  const idSet = new Set(ids);
  const tasks = w.tasks.filter((t) => idSet.has(t.编号));
  const filtered = matchingTasks(tasks, query);
  if (!tasks.length) return null;
  return (
    <section className="unmentioned" aria-label="本批未提及的任务">
      <h3>{tasks.length} 项任务没有直接关联的消息，沿用原值</h3>
      {tasks.length > 6 && (
        <label className="task-search">
          <Search />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            aria-label="搜索未提及的任务"
            placeholder="按编号、工作项或责任人筛选"
          />
        </label>
      )}
      {!filtered.length && <p role="status">没有匹配的任务</p>}
      <Pages key={query} size={6}>
        {filtered.map((t) =>
          go ? (
            <button key={t.编号} className="unmentioned-task" onClick={() => go("results", t.编号)}>
              <span>
                <code>{t.编号}</code> {t.工作项}
              </span>
              <ArrowRight />
            </button>
          ) : (
            <p key={t.编号}>
              <code>{t.编号}</code> {t.工作项}
            </p>
          ),
        )}
      </Pages>
    </section>
  );
}

export function Summary({ w, go, busy, position, onPosition }: Props) {
  const [local, setLocal] = useState<BriefPosition>({ batch: w.batch_id, question: "priority" });
  const { question, owner } = position?.batch === w.batch_id ? position : local;
  const select = (question: BriefPosition["question"], owner?: string | null) => {
    const next = { batch: w.batch_id, question, owner };
    setLocal(next);
    onPosition?.(next);
  };
  const [report, setReport] = useState(false);
  const s = summaryOf(w);
  const skipped = w.analysis?.status === "skipped";
  const data = findings(w);
  const { risks, changes, followups, unchanged } = data;
  const priority = question === "priority";
  const first =
    risks.length || changes.length ? [...risks, ...changes] : followups.length ? followups : unchanged;
  const owners = new Map<string | null, number>();
  for (const f of followups) {
    const name = f.owner ?? null;
    owners.set(name, (owners.get(name) ?? 0) + 1);
  }
  const selected = question === "followups" && owner !== undefined && owners.has(owner) ? owner : undefined;
  const rows = priority
    ? first
    : selected !== undefined
      ? followups.filter((f) => (f.owner ?? null) === selected)
      : data[question];
  const lead = rows[0];
  const more = rows.slice(1);
  const deferred = w.deferred_corrections?.filter((c) => c.origin === "current").length ?? 0;
  const messages = skipped
    ? deferred
      ? "已暂缓 " + deferred + " 条更正，本批未调用模型"
      : "沿用已有核对记录，本批未调用模型"
    : "已核对 " +
      w.tasks.length +
      " 项任务和 " +
      s.new_record_count +
      " 条消息" +
      (deferred ? "，暂缓 " + deferred + " 条更正" : "");
  const empty = {
    priority: s.decision_count ? "本批建议都已处理，可以核对最终结果。" : "本批没有改表建议或待跟进事项。",
    risks: "本批分析没有列出新的风险提醒。",
    followups: "目前没有未结的跟进动作、待办或暂缓提醒。",
    unchanged: "本批没有单独记录保留原值的原因。",
  };
  const pending = changes.length;
  const missing = w.ai_summary?.unmentioned_task_ids ?? [];
  const showUnmentioned = question === "unchanged" && missing.length > 0 && !skipped;
  const pendingList = priority && risks.length === 1 && pending > 0;
  const heading = pendingList
    ? "待确认建议 · " + pending
    : priority && !risks.length && pending > 1
      ? "其他待确认建议"
      : question === "followups"
        ? "其他跟进事项"
        : question === "unchanged"
          ? "其他保留原值的记录"
          : question === "risks"
            ? "其他风险"
            : "接下来";
  return (
    <section aria-label="AI 工作摘要" className="assistant">
      <div className="assistant-head">
        <div>
          <h1>有据 AI 项目助理</h1>
          <p>
            {messages}
            {!!s.skipped_duplicate_count && "，跳过 " + s.skipped_duplicate_count + " 条重复"}
          </p>
        </div>
        <div className="brief-actions">
          <button className="secondary report-open" disabled={busy} onClick={() => setReport(true)}>
            整理进展汇报
          </button>
          {go && (
            <button className="primary" disabled={busy} onClick={() => go(pending ? "review" : "results")}>
              {pending ? "核对 " + pending + " 条建议" : "查看结果"} <ArrowRight />
            </button>
          )}
        </div>
      </div>
      <div className="questions" role="group" aria-label="按问题查看本批分析">
        {(Object.keys(questions) as (keyof typeof questions)[]).map((key) => (
          <button key={key} aria-pressed={question === key} onClick={() => select(key)}>
            {questions[key]}
          </button>
        ))}
      </div>
      {question === "followups" && owners.size > 1 && (
        <div className="owner-filter" role="group" aria-label="筛选跟进人">
          <button aria-pressed={selected === undefined} onClick={() => select("followups")}>
            全部 <span>{followups.length}</span>
          </button>
          {Array.from(owners, ([name, n]) => (
            <button
              key={JSON.stringify(name)}
              aria-pressed={selected === name}
              onClick={() => select("followups", name)}
            >
              {name ?? "未指定"} <span>{n}</span>
            </button>
          ))}
        </div>
      )}
      <div aria-live="polite" className="sr-only">
        {questions[question]}
        {lead?.title || (showUnmentioned ? missing.length + " 项沿用原值" : empty[question])}
      </div>
      <div key={JSON.stringify([question, selected])} className="answers">
        {lead ? (
          <FindingCard key={lead.key} f={lead} w={w} go={go} lead />
        ) : showUnmentioned ? null : (
          <div className="spotlight no-finding">
            <h2>{empty[question]}</h2>
          </div>
        )}
        {more.length > 0 && (
          <section className="more-findings">
            <div className="findings-head">
              <h2>{heading}</h2>
              {pendingList && <span>逐条核对原话后再写入任务表</span>}
            </div>
            <Pages key={more.length} size={8}>
              {more.map((f) => (
                <FindingCard key={f.key} f={f} w={w} go={go} />
              ))}
            </Pages>
          </section>
        )}
        {showUnmentioned && <Unmentioned w={w} ids={missing} go={go} />}
      </div>
      {priority && !!followups.length && first !== followups && (
        <div className="brief-end">
          <button
            className="link"
            onClick={() => {
              select("followups");
              window.scrollTo(0, 0);
            }}
          >
            查看 {followups.length} 项跟进 <ArrowRight />
          </button>
        </div>
      )}
      <Statistics w={w} />
      {report && <Report key={w.revision} w={w} data={data} example={!go} close={() => setReport(false)} />}
    </section>
  );
}
