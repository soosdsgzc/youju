import { useEffect, useState } from "react";
import { Check, ChevronRight, History as HistoryIcon, LoaderCircle } from "lucide-react";
import { type Workspace } from "../../lib/api";
import {
  conversations,
  threadGroup,
  threadStatus,
  threadTitle,
  type History,
  type Journal,
} from "../../lib/conversation";
import { current, states } from "../../lib/review";
import { Pages } from "../Common";
import { AI, Box, Cite, Sources, type Session, type Show, ui } from "./shared";
import { Overview, Reply } from "./Responses";
import { stages } from "./Execution";
import { titleFor } from "./Approval";

type Item = History["entries"][number];
const categories = [
  ["all", "全部"],
  ["pending", "待确认"],
  ["ready", "未核对"],
  ["done", "已处理"],
  ["archive", "归档"],
] as const;

function when(at: string) {
  const d = new Date(at);
  if (!Number.isFinite(d.getTime())) return "";
  return d.getMonth() + 1 + " 月 " + d.getDate() + " 日 " + d.toTimeString().slice(0, 8);
}

export function RecordList({
  w,
  journal,
  show,
  running = false,
}: {
  w: Workspace;
  journal?: Journal;
  show: Show;
  running?: boolean;
}) {
  const ds = current(w),
    left = w.counts.pending;
  const stage = journal?.steps.at(-1)?.stage;
  const events = [
    ...(w.activity ?? []).map((item) => ({ at: item.at, item })),
    ...(journal?.turns ?? []).map((turn) => ({ at: turn.at, turn })),
  ].sort((a, b) => a.at.localeCompare(b.at));
  const steps = [
    [
      "读取资料",
      w.tasks.length + " 项任务，" + (w.files.chat?.record_count ?? w.chats.length) + " 条消息。",
    ],
    [
      w.practice ? "载入示例分析记录" : w.analysis?.status === "skipped" ? "恢复已有结果" : "核对变更",
      w.analysis
        ? w.practice
          ? "本次未调用模型。"
          : (w.analysis.calls != null ? "模型调用 " + w.analysis.calls + " 次。" : "") +
            (w.analysis.duration_ms ? "用时 " + (w.analysis.duration_ms / 1000).toFixed(2) + " 秒。" : "")
        : running
          ? stage
            ? stages[stage]
            : "正在读取资料"
          : stage === "failed"
            ? "分析失败，尚未生成结果。"
            : "尚未开始或上次未完成。",
    ],
    [
      "核实风险",
      w.risks.filter((r) => r.origin === "current").length +
        " 处风险，" +
        w.actions.filter((a) => a.state === "open").length +
        " 项跟进。",
    ],
    [
      "确认变更",
      "共 " + ds.length + " 条建议，已处理 " + (ds.length - left) + " 条，待确认 " + left + " 条。",
    ],
    [
      "交接汇报",
      w.exported.available
        ? "已生成交接文件。"
        : w.can_export
          ? "可以生成交接文件。"
          : "可以先预览汇报草稿。",
    ],
  ];
  return (
    <>
      <div className={ui("log-head")}>
        <strong>
          {w.files.task_table.name} · 第 {w.batch_seq} 批
        </strong>
        <p>{w.files.chat?.name}</p>
      </div>
      <ol className={ui("trail")}>
        {steps.map(([title, text], i) => {
          if (!w.analysis && i > 1) return null;
          const passed =
            i === 0 || (!!w.analysis && (i < 3 || (i === 3 && !left) || (i === 4 && w.exported.available)));
          return (
            <li
              className={ui(passed ? "passed" : i === 1 || i === 3 || !left ? "now" : "later")}
              key={title}
            >
              <span className={ui("point")}>{passed ? <Check size={14} /> : i + 1}</span>
              <div>
                <b>{title}</b>
                <p>{text}</p>
                {i === 1 && journal?.steps.length ? (
                  <details className={ui("log-detail")}>
                    <summary>查看时间点</summary>
                    {journal.steps.map((x, j) => (
                      <p key={j}>
                        {x.at.substring(11, 19)}　{stages[x.stage]}
                      </p>
                    ))}
                  </details>
                ) : null}
              </div>
            </li>
          );
        })}
      </ol>
      <div className={ui("event-list")}>
        <h3>后续处理 · {events.length}</h3>
        {!events.length && (
          <p>
            {w.activity?.length === 0 && ds.some((d) => d.state !== "pending")
              ? "早期对话没有逐次操作记录，已保存的决定可在变更中查看。"
              : "每次追问、回答和处理决定都会保存在这里。"}
          </p>
        )}
        {events.map((entry, i) => {
          const number = String(i + 1).padStart(2, "0");
          if ("turn" in entry) {
            const { turn } = entry;
            return (
              <details
                key={turn.id}
                className={ui("question-event")}
                onToggle={(e) => {
                  if (e.currentTarget.open) e.currentTarget.scrollIntoView?.({ block: "nearest" });
                }}
              >
                <summary>
                  <code>{number}</code>
                  <span>追问 · {turn.question}</span>
                  <ChevronRight size={14} />
                </summary>
                <section>
                  <AI />{" "}
                  <small>
                    {turn.answer ? "当时的回答" : "尚未回答"} · {when(turn.answered_at || turn.at)}
                  </small>
                  {turn.answer && <Reply w={w} show={show} reply={turn.answer} compact />}
                </section>
              </details>
            );
          }
          return (
            <div className={ui("action-event")} key={entry.at + i}>
              <code>{number}</code>
              <p>
                {entry.item.text}
                {entry.item.evidence_ids.map((id, index) => (
                  <Cite key={id} n={index + 1} w={w} id={id} show={show} />
                ))}
                <small>{when(entry.at)}</small>
              </p>
            </div>
          );
        })}
      </div>
    </>
  );
}

export function Archive({ w, journal, close }: { w: Workspace; journal: Journal; close: () => void }) {
  const [refs, setRefs] = useState<string[]>();
  const show: Show = (_, ids) => setRefs(ids);
  return (
    <Box title={"第 " + w.batch_seq + " 批 · 只读归档"} close={close} wide>
      <div className={ui("archive")}>
        <div className={ui("sent")}>
          <div className={ui("bubble")}>{journal.question || "今天群聊里有哪些变动和风险？"}</div>
        </div>
        <AI />
        {journal.opening ? (
          <Reply w={w} show={show} reply={journal.opening} compact />
        ) : (
          <Overview w={w} show={show} />
        )}
        {current(w).map((d) => (
          <details key={d.id} className={ui("question-event")}>
            <summary>
              <span>
                {states[d.state]} · {titleFor(w, d)}
              </span>
              <ChevronRight size={14} />
            </summary>
            <section>
              {d.changes.map((c) => (
                <p key={c.field}>
                  {c.field}　{c.before} → {c.after}
                  {(d.state === "rejected" || d.state === "deferred") && (
                    <small>原建议为「{c.proposed}」，未写入</small>
                  )}
                </p>
              ))}
              {d.reason && <p>{d.reason}</p>}
              <Sources w={w} ids={d.evidence_ids} />
            </section>
          </details>
        ))}
      </div>
      <RecordList w={w} journal={journal} show={show} />
      {refs && (
        <Box title="当时的依据" close={() => setRefs(undefined)}>
          <Sources w={w} ids={refs} />
        </Box>
      )}
    </Box>
  );
}

export function Previous({
  s,
  open,
  start,
  close,
}: {
  s: Session;
  open: (id: string) => void;
  start: () => void;
  close: () => void;
}) {
  const [list, setList] = useState<History>();
  const [archive, setArchive] = useState<Journal>();
  const [loading, setLoading] = useState(false);
  const [issue, setIssue] = useState("");
  const [query, setQuery] = useState("");
  const [group, setGroup] = useState<(typeof categories)[number][0]>("all");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    conversations
      .list()
      .then((data) => {
        if (active) setList(data);
      })
      .catch(() => {
        if (active) setIssue("无法读取历史对话，请检查本机服务。");
      });
    return () => {
      active = false;
    };
  }, [attempt]);
  async function pick(item: Item) {
    if (!item.archived) {
      open(item.workspace_id);
      return;
    }
    setLoading(true);
    setIssue("");
    try {
      const data = await conversations.read(item);
      if (!data.archive) throw Error();
      setArchive(data);
    } catch {
      setIssue("这批归档暂时无法打开，请重试。");
    } finally {
      setLoading(false);
    }
  }
  const needle = query.trim().toLowerCase();
  const shown =
    list?.entries.filter((row) => {
      if (group !== "all" && threadGroup(row) !== group) return false;
      const keywords = [
        threadTitle(row),
        row.title,
        row.table,
        ...(row.references ?? []),
        threadStatus(row, s.canAnalyze),
      ];
      return !needle || keywords.join(" ").toLowerCase().includes(needle);
    }) ?? [];
  return (
    <Box title="历史对话" close={close}>
      <div className={ui("sim-note")}>
        <HistoryIcon size={15} />
        仅显示你可访问的对话，打开时不会重新分析。
      </div>
      {!!list?.entries.length && (
        <>
          <input
            type="search"
            className={ui("history-search")}
            placeholder="搜索项目、批次号或文件名"
            aria-label="搜索历史对话"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <div className={ui("thread-filters")} role="group" aria-label="按对话进度筛选">
            {categories.map(([key, label]) => (
              <button key={key} type="button" aria-pressed={group === key} onClick={() => setGroup(key)}>
                {label}
                {key === "pending" && list.entries.some((r) => threadGroup(r) === "pending") && (
                  <span aria-hidden="true">
                    {list.entries.filter((r) => threadGroup(r) === "pending").length}
                  </span>
                )}
              </button>
            ))}
          </div>
        </>
      )}
      {issue && (
        <div role="alert" className={ui("alert")}>
          {issue}
          <button
            className={ui("text")}
            onClick={() => {
              setIssue("");
              setAttempt((a) => a + 1);
            }}
          >
            重试
          </button>
        </div>
      )}
      {((!list && !issue) || loading) && (
        <p role="status">
          <LoaderCircle className="spin" /> 正在读取
        </p>
      )}
      {list && !!list.unreadable && <small>{list.unreadable} 条记录无法读取，已保留原文件。</small>}
      <div className={ui("history-menu")}>
        {list && !shown.length && (
          <p>
            {list.entries.length ? (
              <>
                没有符合条件的对话。
                <button
                  className={ui("text accented")}
                  onClick={() => {
                    setQuery("");
                    setGroup("all");
                  }}
                >
                  清除筛选
                </button>
              </>
            ) : (
              "还没有对话。添加任务表后，可在这里继续核对。"
            )}
          </p>
        )}
        <Pages size={10} key={group + ":" + query}>
          {shown.map((row) => {
            const here = row.workspace_id === s.w?.workspace_id && !row.archived;
            return (
              <button
                key={row.workspace_id + row.batch_seq}
                className={ui("thread", here && "on")}
                disabled={loading}
                onClick={() => pick(row)}
              >
                <strong title={row.title}>{threadTitle(row)}</strong>
                {!!row.references?.length && (
                  <span className={ui("thread-ref")}>{row.references.join(" · ")}</span>
                )}
                <small>
                  {here && (
                    <>
                      当前对话
                      <i />
                    </>
                  )}
                  <span data-pending={threadGroup(row) === "pending"}>
                    {threadStatus(row, s.canAnalyze)}
                  </span>
                  <i />
                  {when(row.updated_at)}
                </small>
              </button>
            );
          })}
        </Pages>
      </div>
      <div className={ui("box-end")}>
        <button className={ui("primary")} onClick={start}>
          新对话
        </button>
      </div>
      {archive?.archive && (
        <Archive w={archive.archive} journal={archive} close={() => setArchive(undefined)} />
      )}
    </Box>
  );
}
