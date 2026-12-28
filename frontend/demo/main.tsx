import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  ArrowUp,
  BookOpen,
  ChevronRight,
  CirclePlay,
  Download,
  FileSpreadsheet,
  FileText,
  ListChecks,
  MessageSquareText,
  RefreshCcw,
  Send,
  UsersRound,
  Undo2,
} from "lucide-react";
import "../app/globals.css";
import "./demo.css";
import { Brand } from "../components/accounts/SessionGate";
import { Meter } from "../components/dialogue/Frame";
import {
  AI,
  Box,
  CopyText,
  Sources,
  ui,
  type Panel,
  type Show,
} from "../components/dialogue/shared";
import { First, Reply, Risk } from "../components/dialogue/Responses";
import { Approval, titleFor } from "../components/dialogue/Approval";
import { Execution } from "../components/dialogue/Execution";
import { Edit } from "../components/Review";
import { useButtonTone, ButtonTone } from "../components/ButtonTone";
import { type Decision, type Operation, type Workspace } from "../lib/api";
import { original, states } from "../lib/review";
import { findings, reportText } from "../lib/assistant";
import type { Answer } from "../lib/conversation";
import { example, decide, files, query } from "./engine";

type Sheet = { name: Panel | "reset" | "result" | "fields"; ids?: string[] };
type Turn = { question: string; answer: Answer; revision: number };
const titles = {
  record: "完整记录",
  materials: "本批资料",
  table: "原任务表",
  chat: "项目群聊",
  changes: "核对任务变更",
  risks: "核实风险",
  report: "交接汇报",
  evidence: "核对原话",
  history: "完整记录",
  tools: "工作区工具",
  upload: "本批资料",
  result: "结果预览",
  reset: "重新体验",
  fields: "逐字段核对",
};
const labels = {
  modify: "修改后确认",
  reject: "否决",
  defer: "暂缓",
  confirm: "确认",
  undo: "撤销",
};
const steps: Panel[] = ["materials", "changes", "risks", "changes", "report"];
function save(data: string, name: string, mime: string) {
  const url = URL.createObjectURL(
    new Blob([data], { type: mime + ";charset=utf-8" }),
  );
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.append(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 30000);
}
function Rows({ w, base }: { w: Workspace; base: boolean }) {
  return (
    <div className="yj-rows">
      {(base ? original(w) : w.tasks).map((t) => (
        <article key={t.编号}>
          <h3>
            <code>{t.编号}</code> {t.工作项}
          </h3>
          <p>
            {t.责任人}　·　{t.截止日}
          </p>
          <p>{t.当前安排}</p>
          <small>验收条件　{t.验收条件}</small>
        </article>
      ))}
    </div>
  );
}
function Workbench() {
  const [w, setW] = useState(example);
  const [focus, setFocus] = useState<string | undefined>(w.decisions[0]?.id);
  const [sheet, setSheet] = useState<Sheet>();
  const [editor, setEditor] = useState<{
    d: Decision;
    mode: Exclude<Operation["action"], "undo">;
  }>();
  const [error, setError] = useState("");
  const [draft, setDraft] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [log, setLog] = useState<string[]>([]);
  const [folded, setFolded] = useState(false);
  const [status, setStatus] = useState("");
  const [last, setLast] = useState<string>();
  const [step, setStep] = useState<number>();
  const [paused, setPaused] = useState(false);
  const [downloaded, setDownloaded] = useState("");
  const [version, setVersion] = useState(0);
  const { tone } = useButtonTone();
  const flow = useRef<HTMLDivElement>(null),
    card = useRef<HTMLDivElement>(null);
  const active = w.decisions.find((d) => d.id === focus);
  const close = () => setSheet(undefined);
  const show: Show = (name, ids) => setSheet({ name, ids });
  const scroll = (target: "top" | "card" | "latest") =>
    requestAnimationFrame(() => {
      const root = flow.current,
        item = card.current;
      if (!root) return;
      root.scrollTop =
        target === "top"
          ? 0
          : target === "card" && item
            ? Math.max(
                0,
                item.getBoundingClientRect().top -
                  root.getBoundingClientRect().top +
                  root.scrollTop -
                  16,
              )
            : root.scrollHeight;
    });
  const choose = (id?: string) => {
    close();
    setStep(undefined);
    setStatus("");
    setLast(undefined);
    setFocus(id);
    scroll("card");
  };
  useEffect(() => {
    if (step === undefined || paused || sheet) return;
    const timer = window.setTimeout(
      () => setStep(step < 2 ? step + 1 : undefined),
      3000,
    );
    return () => window.clearTimeout(timer);
  }, [step, paused, sheet]);
  const replay = () => {
    close();
    setPaused(false);
    setStep(0);
    scroll("top");
  };
  function ask(q: string) {
    const question = q.trim();
    if (!question) return;
    const answer = query(w, question, turns.at(-1)?.answer.focus_id);
    setTurns((prev) => [
      ...prev.slice(-19),
      { question, answer, revision: w.revision },
    ]);
    setDraft("");
    setStep(undefined);
    close();
    scroll("latest");
  }
  async function submit(id: string, op: Operation) {
    try {
      const next = decide(w, id, op),
        d = next.decisions.find((d) => d.id === id)!;
      const nextRow =
        op.action === "undo"
          ? d
          : (next.decisions.find(
              (x) => x.state === "pending" && x.task_id === d.task_id,
            ) ?? next.decisions.find((x) => x.state === "pending"));
      setW(next);
      setFocus(nextRow?.id);
      setError("");
      close();
      setDownloaded("");
      setLog((prev) => [
        ...prev,
        d.task_id +
          " · " +
          labels[op.action] +
          " · " +
          titleFor(next, d) +
          (op.reason ? "（" + op.reason + "）" : ""),
      ]);
      setStatus(
        {
          confirm: "已确认，示例表已更新",
          modify: "已按修改更新示例表",
          reject: "已否决，保留原值",
          defer: "已暂缓，保留原值",
          undo: "已撤销，回到待处理",
        }[op.action],
      );
      setLast(op.action === "undo" ? undefined : id);
      scroll("card");
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    }
  }
  const reset = () => {
    const fresh = example();
    setW(fresh);
    setFocus(fresh.decisions[0]?.id);
    close();
    setEditor(undefined);
    setError("");
    setDraft("");
    setTurns([]);
    setLog([]);
    setStatus("");
    setLast(undefined);
    setStep(undefined);
    setFolded(false);
    setDownloaded("");
    setVersion((v) => v + 1);
    scroll("top");
  };
  const download = (kind: "csv" | "note") => {
    if (!w.can_export) return;
    const data = files(w);
    if (kind === "csv") save(data.csv, "有据-示例交接表.csv", "text/csv");
    else save(data.note, "有据-示例变更说明.md", "text/markdown");
    setDownloaded(kind === "csv" ? "已生成七列任务表" : "已生成变更说明");
    setW({
      ...w,
      exported: {
        available: true,
        snapshot_revision: w.revision,
        exported_at: new Date().toISOString(),
      },
    });
  };
  function edit(d: Decision, mode: Exclude<Operation["action"], "undo">) {
    close();
    setError("");
    setEditor({ d, mode });
  }
  const report = reportText(w, findings(w), true);
  const pending = w.counts.pending;
  const choice = (id: number) => {
    if (step !== undefined && id < 3) {
      setStep(id);
      return;
    }
    if (id === 3 && pending) {
      choose(w.decisions.find((d) => d.state === "pending")?.id);
      return;
    }
    setStep(undefined);
    show(steps[id]);
  };
  const session = {
    w,
    active,
    mode: undefined,
    problem: undefined,
    staged: undefined,
    canAnalyze: true,
    submit,
    go: (v: string) => setSheet({ name: v === "review" ? "fields" : "result" }),
  };
  const toggleCard = () =>
    choose(active?.id ?? w.decisions.find((d) => d.state === "pending")?.id);
  return (
    <>
      <div
        className={ui(
          "paper app",
          folded && "compact",
          step !== undefined && "running",
        )}
        data-tone={tone}
        data-dialogue={tone}
      >
        <div role="banner" className={ui("top") + " yj-top"}>
          <Brand />
          <span className={ui("title-divider vert") + " yj-title"} />
          <button
            className={ui("title menu-trigger") + " yj-title"}
            onClick={() => show("tools")}
          >
            项目群 · 进展核对
          </button>
          <button
            className="yj-tag"
            onClick={() => show("tools")}
            aria-label="示例说明与设置"
          >
            公开示例
          </button>
          <div className={ui("fill")} />
          <div className={ui("top-actions")}>
            <button
              onClick={replay}
              className={ui("replay")}
              aria-label="回放执行"
              title="回放执行"
            >
              <CirclePlay size={17} />
              <span>回放执行</span>
            </button>
            <button
              onClick={() => show("record")}
              className={ui("top-nav") + " yj-history"}
              aria-label="完整记录"
            >
              <BookOpen />
              <span>完整记录</span>
            </button>
            <button
              onClick={() => setSheet({ name: "reset" })}
              className={ui("top-nav")}
              aria-label="重新体验"
              title="重新体验"
            >
              <RefreshCcw />
              <span>重新体验</span>
            </button>
          </div>
        </div>
        <div className={ui("shell")}>
          <Meter
            s={session}
            playing={step !== undefined}
            paused={paused}
            running={step !== undefined}
            step={step ?? 3}
            folded={folded}
            fold={() => setFolded(!folded)}
            choose={choice}
            show={show}
            count={log.length}
          />
          <div
            className={ui("chat-work")}
            role="main"
            aria-label="有据公开示例"
          >
            <div
              className={ui("scroll flow conversation")}
              ref={flow}
              tabIndex={0}
              aria-label="对话内容"
            >
              <div className={ui("column transcript")}>
                <div className={ui("sent opening")}>
                  <div className="yj-files">
                    <button onClick={() => show("table")}>
                      <FileSpreadsheet size={15} />
                      任务表.csv
                    </button>
                    <button onClick={() => show("chat")}>
                      <MessageSquareText size={15} />
                      项目群聊.csv
                    </button>
                  </div>
                  <div className={ui("bubble")}>
                    今天群聊里有哪些变动和风险？
                  </div>
                </div>
                {step !== undefined ? (
                  <Execution
                    w={w}
                    show={show}
                    play
                    step={step}
                    paused={paused}
                    toggle={() => setPaused(!paused)}
                    finish={() => setStep(undefined)}
                    restoring={false}
                    skipModel={false}
                  />
                ) : (
                  <>
                    <First w={w} s={session} show={show} ask={ask} />
                    <div ref={card}>
                      {status && (
                        <div className="yj-status" role="status">
                          {status}
                          {last && (
                            <button
                              onClick={() => submit(last, { action: "undo" })}
                            >
                              <Undo2 size={14} />
                              撤销
                            </button>
                          )}
                        </div>
                      )}
                      <Approval
                        key={version + "-" + (active?.id || "done")}
                        s={session}
                        w={w}
                        show={show}
                        edit={edit}
                        choose={choose}
                        finished={!active && !pending}
                      />
                    </div>
                    <div role="log" aria-label="示例追问">
                      {turns.map((t, i) => (
                        <article className={ui("turn")} key={i}>
                          <div className={ui("sent")}>
                            <div className={ui("bubble")}>{t.question}</div>
                          </div>
                          <AI />
                          <Reply
                            w={w}
                            show={show}
                            reply={t.answer}
                            ask={ask}
                            compact
                            revision={t.revision}
                          />
                        </article>
                      ))}
                    </div>
                  </>
                )}
              </div>
            </div>
            <div className={ui("column dock") + " yj-dock"}>
              <div className={ui("suggestions") + " yj-quick"}>
                <button
                  className={ui("qbutton")}
                  onClick={() => ask("W-02，帮我回复客户")}
                >
                  <Send />
                  起草客户回复
                </button>
                <button
                  className={ui("qbutton")}
                  onClick={() => ask("谁要跟进？")}
                >
                  <UsersRound />
                  谁要跟进？
                </button>
                <button className={ui("qbutton")} onClick={toggleCard}>
                  <ListChecks />
                  {pending ? "核对变更 " + pending : "查看结果"}
                </button>
                <button
                  className={ui("qbutton")}
                  onClick={() => show("report")}
                >
                  <FileText />
                  交接汇报
                </button>
              </div>
              <form
                className="yj-form"
                onSubmit={(e) => {
                  e.preventDefault();
                  ask(draft);
                }}
              >
                <button
                  type="button"
                  aria-label="查看两份资料"
                  onClick={() => show("materials")}
                >
                  <FileSpreadsheet size={18} />
                </button>
                <input
                  value={draft}
                  onChange={(e) => setDraft(e.target.value)}
                  maxLength={160}
                  aria-label="在示例中追问"
                  placeholder="问问示例，如 W-01 谁接手了？"
                  autoComplete="off"
                />
                <button
                  type="submit"
                  aria-label="发送追问"
                  disabled={!draft.trim()}
                >
                  <ArrowUp size={18} />
                </button>
              </form>
              <button onClick={() => show("tools")} className="yj-disclosure">
                虚构资料 · 示例问答 · 不调用模型，刷新重置
              </button>
            </div>
          </div>
        </div>
        {sheet && (
          <Box
            key={sheet.name}
            title={titles[sheet.name]}
            close={close}
            wide={["report", "result", "table"].includes(sheet.name)}
          >
            <div className="yj-panel">
              {sheet.name === "evidence" && (
                <>
                  <Sources
                    w={w}
                    ids={sheet.ids ?? []}
                    terms={["18 日", "本期依然不做", "周宁接手", "19 日"]}
                  />
                  {sheet.ids?.some((id) => ["B-02", "B-03"].includes(id)) && (
                    <button
                      className={ui("primary")}
                      onClick={() => ask("W-02，帮我回复客户")}
                    >
                      <Send size={15} />
                      起草客户回复
                    </button>
                  )}
                </>
              )}
              {sheet.name === "chat" && (
                <Sources w={w} ids={w.chats.map((c) => c.编号)} />
              )}
              {sheet.name === "risks" && (
                <Risk w={w} risk={w.risks[0]} show={show} />
              )}
              {sheet.name === "table" && <Rows w={w} base />}
              {sheet.name === "result" && (
                <>
                  <Rows w={w} base={false} />
                  <button
                    className={ui("primary")}
                    onClick={() => show("report")}
                  >
                    交接汇报
                  </button>
                </>
              )}
              {sheet.name === "materials" && (
                <>
                  <p>本批只读入两份虚构资料。所有修改都保留在这次浏览中。</p>
                  <button className="yj-line" onClick={() => show("table")}>
                    <FileSpreadsheet />
                    任务表.csv · 4 项任务
                    <ChevronRight />
                  </button>
                  <button className="yj-line" onClick={() => show("chat")}>
                    <MessageSquareText />
                    项目群聊.csv · 6 条消息
                    <ChevronRight />
                  </button>
                </>
              )}
              {sheet.name === "changes" && (
                <>
                  {w.decisions.map((d) => (
                    <button
                      className="yj-line"
                      key={d.id}
                      onClick={() => choose(d.id)}
                    >
                      <span>
                        <small>
                          {d.task_id}　{states[d.state]}
                        </small>
                        <br />
                        {titleFor(w, d)}
                      </span>
                      <ChevronRight />
                    </button>
                  ))}
                  <button
                    className={ui("secondary")}
                    onClick={() => setSheet({ name: "result" })}
                  >
                    结果预览
                  </button>
                </>
              )}
              {sheet.name === "fields" && active && (
                <>
                  <h3>
                    {active.task_id}　{titleFor(w, active)}
                  </h3>
                  {active.changes.map((c) => (
                    <p key={c.field}>
                      {c.field}　{c.before} →{" "}
                      {active.state === "pending" ? c.proposed : c.after}
                    </p>
                  ))}
                  <Sources w={w} ids={active.evidence_ids} />
                  {active.state === "pending" ? (
                    <button
                      className={ui("primary")}
                      onClick={() => edit(active, "modify")}
                    >
                      修改建议
                    </button>
                  ) : (
                    <button
                      className={ui("secondary")}
                      onClick={() => submit(active.id, { action: "undo" })}
                    >
                      撤销
                    </button>
                  )}
                </>
              )}
              {sheet.name === "record" && (
                <>
                  <p>
                    公开样例中有 4 项任务、6
                    条消息。已载入原有分析结果，等待核对 3
                    条变更。此页面没有发起模型请求。
                  </p>
                  {log.map((s, i) => (
                    <p className="yj-event" key={i}>
                      {i + 1}　{s}
                    </p>
                  ))}
                  <button className={ui("secondary")} onClick={replay}>
                    <CirclePlay size={16} />
                    回放执行
                  </button>
                </>
              )}
              {sheet.name === "report" && (
                <>
                  <div className="yj-banner">
                    {pending
                      ? "草稿 · 还有 " + pending + " 条建议待处理"
                      : "已处理全部 3 条建议，可以交接"}
                  </div>
                  <div className="yj-actions">
                    {pending ? (
                      <button
                        className={ui("primary")}
                        onClick={() =>
                          choose(
                            w.decisions.find((d) => d.state === "pending")?.id,
                          )
                        }
                      >
                        继续核对
                      </button>
                    ) : (
                      <>
                        <button
                          className={ui("primary")}
                          onClick={() => download("csv")}
                        >
                          <Download size={16} />
                          下载七列表
                        </button>
                        <button
                          className={ui("secondary")}
                          onClick={() => download("note")}
                        >
                          <FileText size={15} />
                          下载变更说明
                        </button>
                      </>
                    )}
                    <CopyText text={report}>复制汇报</CopyText>
                  </div>
                  {downloaded && <small role="status">{downloaded}</small>}
                  <p className="yj-note">{report}</p>
                  <button
                    className={ui("text accented")}
                    onClick={() => setSheet({ name: "result" })}
                  >
                    查看当前任务表
                    <ChevronRight size={14} />
                  </button>
                </>
              )}
              {sheet.name === "tools" && (
                <>
                  <h3>有据 · 任务核对台</h3>
                  <p>
                    这是公开演示。分析结果来自两份虚构资料，追问只查找这批记录。确认、暂缓、修改和撤销都会影响当前交接表。
                  </p>
                  <p>
                    不接收文件，不调用模型，不会替你发送客户消息。刷新会清空本次操作。
                  </p>
                  <button className="yj-line" onClick={() => show("materials")}>
                    查看两份资料
                    <ChevronRight />
                  </button>
                  <button className="yj-line" onClick={() => show("record")}>
                    查看完整记录
                    <ChevronRight />
                  </button>
                  <ButtonTone />
                </>
              )}
              {sheet.name === "reset" && (
                <>
                  <p>
                    清空本次示例的操作和追问，恢复最初的 3
                    条待核对建议。已下载的文件会保留。
                  </p>
                  <div className="yj-actions">
                    <button className={ui("secondary")} onClick={close}>
                      取消
                    </button>
                    <button className={ui("primary")} onClick={reset}>
                      恢复示例
                    </button>
                  </div>
                </>
              )}
            </div>
          </Box>
        )}
      </div>
      {editor && (
        <Edit
          w={w}
          d={editor.d}
          mode={editor.mode}
          busy={false}
          submit={submit}
          close={() => setEditor(undefined)}
          error={error ? <p role="alert">{error}</p> : null}
        />
      )}
    </>
  );
}

createRoot(document.getElementById("root")!).render(<Workbench />);
