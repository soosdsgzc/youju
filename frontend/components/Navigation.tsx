import { useState } from "react";
import {
  ArrowUpRight,
  Check,
  ChevronLeft,
  ChevronRight,
  CircleSlash,
  Clock3,
  Download,
  FileText,
  Flag,
  FolderClosed,
  Gauge,
  HardDrive,
  History,
  Inbox,
  Layers,
  ListChecks,
  LockKeyhole,
  MessageCircleMore,
  Minus,
  RefreshCw,
  RotateCcw,
  Search,
  Table2,
  TriangleAlert,
} from "lucide-react";
import type { Decision, Workspace } from "../lib/api";
import { batch, current, label, matchingTasks, states, type View } from "../lib/review";
import { Modal } from "./Common";
import { DetailLinks } from "./accounts/TopBar";
import { useButtonTone } from "./ButtonTone";

export function Brand() {
  return (
    <div className="brand">
      <span className="logo" role="img" aria-label="NOEMA" />
      <strong>有据</strong>
    </div>
  );
}

function Thread() {
  return (
    <svg className="thread" aria-hidden="true" viewBox="0 0 262 277" fill="none" preserveAspectRatio="none">
      {Array.from({ length: 7 }, (_, i) => (
        <path
          key={i}
          d={`M -12 ${184 - i * 9} C 78 ${148 + i * 13}, 116 ${12 + i * 10}, 276 ${56 - i * 7}`}
          stroke={i < 3 ? "#dc7a4e" : "#b0a08b"}
          strokeWidth=".8"
          opacity={i < 3 ? ".4" : ".28"}
        />
      ))}
    </svg>
  );
}

export function Mark({ state }: { state: Decision["state"] }) {
  if (state === "pending") return <i className="dot" aria-label="待处理" />;
  if (state === "deferred") return <Clock3 className="amber" aria-label="已暂缓" />;
  if (state === "rejected") return <CircleSlash aria-label="已否决" />;
  return <Check className="ok" aria-label={states[state]} />;
}

export type Navigate = (view: View, taskId?: string, recordId?: string) => void;
type Props = {
  w: Workspace | null;
  view: View;
  taskId?: string;
  active?: Decision;
  go: Navigate;
  busy: boolean;
  analyzing: boolean;
  restart: () => void;
  refresh: () => void;
  exportFiles: () => void;
  help: () => void;
};

function followupCount(w: Workspace) {
  return (
    (w.actions ?? []).filter((a) => a.state === "open").length +
    w.items.filter((i) => i.state === "open").length +
    (w.deferred_corrections ?? []).length
  );
}
export function Navigation(props: Props) {
  const { tone } = useButtonTone();
  const { w, view, taskId, active, go, busy, analyzing, restart, refresh, exportFiles, help } = props;
  const [opened, setOpened] = useState(false);
  const [query, setQuery] = useState("");
  const [browsing, setBrowsing] = useState<{ page: number; anchor?: string }>();
  const working = w && (w.analysis || w.history.has_history) && !analyzing;
  const decisions = w ? current(w) : [];
  const byTask = new Map<string, Decision[]>();
  for (const decision of decisions) {
    const group = byTask.get(decision.task_id) ?? [];
    group.push(decision);
    byTask.set(decision.task_id, group);
  }
  const riskTasks = new Set(w?.risks.filter((r) => r.origin === "current").map((r) => r.task_id));
  const allTasks = w?.tasks ?? [];
  const key = query.trim();
  const matched = matchingTasks(allTasks, key);
  function mainDecision(id: string) {
    const list = byTask.get(id) ?? [];
    return (
      list.find((d) => d.state === "pending") ??
      list.find((d) => d.state === "deferred") ??
      list.find((d) => d.state !== "rejected") ??
      list[0]
    );
  }
  const pageSize = 6;
  const selectedTask = view === "review" || view === "results" ? taskId : undefined;
  const selectedIndex = matched.findIndex((t) => t.编号 === selectedTask);
  const pageCount = Math.ceil(matched.length / pageSize);
  const requested =
    browsing && browsing.anchor === selectedTask ? browsing.page : Math.floor(selectedIndex / pageSize);
  const page = Math.max(0, Math.min(requested, pageCount - 1));
  const shown = matched.slice(page * pageSize, (page + 1) * pageSize);
  const done = w ? decisions.length - w.counts.pending : 0;
  const openFollowups = w ? followupCount(w) : 0;
  const change: Navigate = (...args) => {
    setOpened(false);
    setBrowsing(undefined);
    setQuery("");
    go(...args);
  };
  const sidebar = (
    <div className="rail-body">
      <div className="rail-scroll">
        {!working ? (
          <>
            <button className="quiet" disabled={busy} onClick={() => change("brief")}>
              返回 AI 对话
            </button>
            <h4>核对步骤</h4>
            <ol className="steps">
              {["导入文件", "AI 分析", "核对建议", "导出交接文件"].map((s, i) => (
                <li key={s} className={i === (analyzing ? 1 : 0) ? "active" : ""}>
                  <span>{i === 0 && analyzing ? <Check /> : i + 1}</span>
                  {s}
                </li>
              ))}
            </ol>
            <Thread />
          </>
        ) : (
          <>
            <nav className="rail-nav" aria-label="工作区">
              {w.analysis && (
                <button
                  className="assistant-nav"
                  aria-current={view === "brief"}
                  onClick={() => change("brief")}
                >
                  <FileText />
                  返回 AI 对话
                </button>
              )}
              {w.analysis && (
                <button aria-current={view === "findings"} onClick={() => change("findings")}>
                  <ListChecks />
                  全部发现
                </button>
              )}
              <button aria-current={view === "files"} onClick={() => change("files")}>
                <FolderClosed />
                本批文件
              </button>
              {!!w.analysis && (
                <button aria-current={view === "review"} onClick={() => change("review")}>
                  <Inbox />
                  核对清单<span>{w.counts.pending}</span>
                </button>
              )}
              <button aria-current={view === "results"} onClick={() => change("results")}>
                <Table2 />
                结果预览
              </button>
            </nav>
            <div className="rail-group">
              <h4>
                任务 <code>{String(w.tasks.length).padStart(2, "0")}</code>
              </h4>
              {allTasks.length > pageSize && (
                <label className="task-search">
                  <Search />
                  <input
                    type="search"
                    aria-label="搜索编号、工作项或责任人"
                    placeholder="编号、工作项或责任人"
                    value={query}
                    onKeyDown={(event) => {
                      if (event.key === "Enter" && !event.nativeEvent.isComposing && matched.length === 1) {
                        const id = matched[0].编号;
                        const main = mainDecision(id);
                        change(main && view !== "results" ? "review" : "results", id, main?.id);
                      }
                    }}
                    onChange={(event) => {
                      setQuery(event.target.value);
                      setBrowsing({ page: 0, anchor: selectedTask });
                    }}
                  />
                </label>
              )}
              {key && (
                <p className="task-matches" role="status">
                  {matched.length ? "找到 " + matched.length + " 项任务" : "没有匹配的任务"}
                </p>
              )}
              {shown.map((t) => {
                const ds = byTask.get(t.编号) ?? [];
                const main = mainDecision(t.编号);
                const selected = taskId === t.编号 && ["review", "results"].includes(view);
                return (
                  <div className="rail-task" key={t.编号}>
                    <button
                      className={selected ? "selected" : ""}
                      onClick={() =>
                        change(main && view !== "results" ? "review" : "results", t.编号, main?.id)
                      }
                    >
                      <div>
                        <code title={t.编号}>{t.编号}</code>
                        <p>{t.工作项}</p>
                      </div>
                      {main ? (
                        <Mark state={main.state} />
                      ) : riskTasks.has(t.编号) ? (
                        <TriangleAlert className="amber" />
                      ) : (
                        <Minus />
                      )}
                    </button>
                    {selected && ds.length > 0 && (
                      <div className="branches">
                        {ds.map((d) => (
                          <button
                            aria-current={view === "review" && active?.id === d.id}
                            key={d.id}
                            onClick={() => change("review", d.task_id, d.id)}
                          >
                            {label(d)}
                            {d.state !== "pending" && <Mark state={d.state} />}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                );
              })}
              {pageCount > 1 && (
                <div className="task-pages">
                  <button
                    className="icon"
                    aria-label="上一页任务"
                    disabled={!page}
                    onClick={() => setBrowsing({ page: page - 1, anchor: selectedTask })}
                  >
                    <ChevronLeft />
                  </button>
                  <span aria-live="polite">
                    {page + 1} / {pageCount}
                  </span>
                  <button
                    className="icon"
                    aria-label="下一页任务"
                    disabled={page + 1 >= pageCount}
                    onClick={() => setBrowsing({ page: page + 1, anchor: selectedTask })}
                  >
                    <ChevronRight />
                  </button>
                </div>
              )}
            </div>
            <nav className="rail-nav extras" aria-label="更多记录">
              <button aria-current={view === "risks"} onClick={() => change("risks")}>
                <Flag />
                风险提醒<span>{w.risks.filter((r) => r.origin === "current").length}</span>
              </button>
              <button aria-current={view === "items"} onClick={() => change("items")}>
                <MessageCircleMore />
                待办与跟进<span>{openFollowups}</span>
              </button>
              <button aria-current={view === "metrics"} onClick={() => change("metrics")}>
                <Gauge />
                增效与成本
              </button>
              {(w.history.has_history || !!w.regroup_records?.length) && (
                <button aria-current={view === "history"} onClick={() => change("history")}>
                  <History />
                  历史记录
                </button>
              )}
            </nav>
          </>
        )}
        <DetailLinks close={() => setOpened(false)} />
      </div>
      <div className="rail-end">
        {w && !analyzing ? (
          <>
            <button
              onClick={() => {
                setOpened(false);
                restart();
              }}
            >
              <RotateCcw />
              新建核对
            </button>
            <button
              className="icon"
              title="刷新工作区"
              aria-label="刷新工作区"
              onClick={() => {
                setOpened(false);
                refresh();
              }}
            >
              <RefreshCw />
            </button>
          </>
        ) : (
          <span>
            <HardDrive />
            本机工作区
          </span>
        )}
      </div>
    </div>
  );
  return (
    <>
      <aside inert={busy}>
        <Brand />
        {sidebar}
      </aside>
      <header data-tone={tone}>
        <Brand />
        <div className="trail">
          {w?.analysis ? (
            <>
              <Layers />
              <b>
                {batch(w).replace(/核对$/, "")}
                <span className="batch-label">核对</span>
              </b>
              <span>{w.chats[0]?.时间.split(/\s+\d{1,2}:/)[0]}</span>
            </>
          ) : (
            <>
              <b>任务核对台</b>
              <span>{analyzing ? "正在分析" : w?.history.has_history ? "继续核对" : "新建核对"}</span>
            </>
          )}
        </div>
        {w?.analysis ? (
          <>
            {decisions.length > 0 ? (
              <div className="progress">
                <div className="dashes" aria-hidden="true">
                  {Array.from({ length: Math.min(6, decisions.length) }, (_, i) => (
                    <i
                      key={i}
                      className={
                        i < (done / decisions.length) * Math.min(6, decisions.length) ? "filled" : ""
                      }
                    />
                  ))}
                </div>
                <span>已处理</span>
                <b>
                  {done} / {decisions.length}
                </b>
              </div>
            ) : (
              <div className="progress progress-quiet">
                <span>本批</span>
                <b>
                  {w.ai_summary?.no_change_work || !w.ai_summary
                    ? openFollowups
                      ? openFollowups + " 项跟进"
                      : "无需改表"
                    : "无待确认"}
                </b>
              </div>
            )}
            <button
              className="secondary export-head"
              disabled={!w.can_export || busy}
              onClick={exportFiles}
              title={w.can_export ? "导出交接文件" : "请先处理全部待核对建议"}
            >
              {w.can_export ? <Download /> : <LockKeyhole />}导出文件
            </button>
          </>
        ) : (
          !analyzing && (
            <button className="quiet help" onClick={help}>
              文件格式 <ArrowUpRight />
            </button>
          )
        )}
        {w?.analysis && view !== "brief" && (
          <button className="quiet mobile-assistant" disabled={busy} onClick={() => change("brief")}>
            AI 助理
          </button>
        )}
        <button
          className="icon menu"
          aria-label="打开核对清单"
          disabled={busy}
          onClick={() => setOpened(true)}
        >
          <ListChecks />
        </button>
      </header>
      {opened && (
        <Modal title="任务核对台" drawer onClose={() => setOpened(false)}>
          {sidebar}
        </Modal>
      )}
    </>
  );
}

export function Footer({
  w,
  go,
  view,
  active,
  help,
}: {
  w: Workspace | null;
  go: Navigate;
  view: View;
  active?: Decision;
  help: () => void;
}) {
  if (!w?.analysis)
    return (
      <footer className="simple">
        <span>文件保存在本机，原件不会被覆盖。</span>
        <button className="quiet" onClick={help}>
          查看文件格式 <ChevronRight />
        </button>
      </footer>
    );
  const ds = current(w);
  if (!ds.length) {
    const remaining = followupCount(w);
    return (
      <footer className="simple">
        <span>本批 {w.tasks.length} 项任务沿用原值</span>
        {remaining > 0 && view !== "items" ? (
          <button className="quiet" onClick={() => go("items")}>
            查看 {remaining} 项跟进 <ChevronRight />
          </button>
        ) : (
          <button className="quiet" onClick={() => go("files")}>
            查看本批文件 <ChevronRight />
          </button>
        )}
      </footer>
    );
  }
  const index = ds.findIndex((d) => d.id === active?.id);
  const prev = ds[index - 1],
    next = ds[index + 1];
  return (
    <footer>
      <div className="counts">
        {(Object.keys(states) as Decision["state"][]).map((k) => (
          <span key={k}>
            {states[k]} <b>{w.counts[k]}</b>
          </span>
        ))}
      </div>
      {view === "review" && (
        <div className="pager">
          {prev && (
            <button className="quiet" onClick={() => go("review", prev.task_id, prev.id)}>
              <ChevronLeft />
              上一条
            </button>
          )}
          {next && (
            <button className="quiet" onClick={() => go("review", next.task_id, next.id)}>
              下一条 <b>{label(next)}</b>
              <ChevronRight />
            </button>
          )}
        </div>
      )}
    </footer>
  );
}
