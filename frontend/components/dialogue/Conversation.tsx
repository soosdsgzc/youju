import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { CircleCheck, Clock3, LoaderCircle, Paperclip, Undo2, X } from "lucide-react";
import type { Decision, Operation } from "../../lib/api";
import { pending } from "../../lib/review";
import type { BriefPosition } from "../Summary";
import { FollowupPicker } from "./FollowupPicker";
import { Edit } from "../Review";
import { useButtonTone } from "../ButtonTone";
import { Header, Meter } from "./Frame";
import { Chips, InputArea } from "./Composer";
import { Approval } from "./Approval";
import { Execution, activeStep } from "./Execution";
import { First, Reply } from "./Responses";
import { Previous } from "./History";
import { Panels, type Sheet } from "./Panels";
import { AI, type Session, type Show, ui } from "./shared";
import { useJournal } from "./useJournal";

type Props = {
  position?: BriefPosition;
  onPosition: (p: BriefPosition) => void;
  s: Session;
  error: ReactNode;
  help: () => void;
  exportFiles: () => void;
  restart: () => void;
  initialText: string;
  setInitialText: (v: string) => void;
};
export function Conversation({
  s,
  position,
  onPosition,
  error,
  help,
  exportFiles,
  restart,
  initialText,
  setInitialText,
}: Props) {
  const { w, mode, problem, notice } = s;
  const followSelected = !!position && position.batch === w?.batch_id && position.question === "followups";
  const { tone } = useButtonTone();
  const processing = mode === "analyze" || !!(w?.write_in_progress && !w.analysis && !problem?.refresh);
  const { journal, post, sending, error: journalError, retry } = useJournal(w, processing);
  const [sheets, setSheets] = useState<Sheet[]>([]);
  const [editor, setEditor] = useState<{ d: Decision; mode: Exclude<Operation["action"], "undo"> }>();
  const [add, setAdd] = useState(false);
  const [folded, setFolded] = useState(false);
  const [play, setPlay] = useState<number>();
  const [paused, setPaused] = useState(false);
  const [draft, setDraft] = useState("");
  const [away, setAway] = useState(false);
  const [submitting, setSubmitting] = useState("");
  const flow = useRef<HTMLDivElement>(null);
  const followEnd = useRef(false);
  const measured = useRef({ height: 0, content: 0 });
  const card = useRef<HTMLDivElement>(null);
  const previousNotice = useRef(notice);
  const latest = useRef<HTMLElement>(null);
  const queued = useRef<string | undefined>(undefined);
  const moveAfter = useRef<"latest" | "card" | "top" | "answer" | undefined>(undefined);
  const playing = play !== undefined;
  const running = processing || playing;
  const fresh = !running && !w?.analysis;
  const stage = journal?.steps.at(-1)?.stage;
  const step = play ?? activeStep(stage);
  const waiting = journal?.turns.filter((t) => !t.answer) ?? [];
  const turns = journal?.turns.filter((t) => t.answer) ?? [];
  const events = (journal?.turns.length ?? 0) + (w?.activity?.length ?? 0);
  const close = () => setSheets((prev) => prev.slice(0, -1));
  const exit = () => setSheets([]);
  const show: Show = (name, ids) => {
    if (name === "upload") {
      setAdd(true);
      return;
    }
    setSheets((prev) => [...prev, { name, ids }]);
  };
  const onExport = () => {
    exit();
    exportFiles();
  };
  function scroll(where: "top" | "latest" | "card" | "answer") {
    const el = flow.current;
    if (!el) return;
    const target = where === "answer" ? latest.current : card.current;
    const y =
      where === "latest"
        ? el.scrollHeight
        : where === "top"
          ? 0
          : Math.max(
              0,
              el.scrollTop +
                (target?.getBoundingClientRect().top ?? 0) -
                el.getBoundingClientRect().top -
                (where === "answer" ? 12 : 52),
            );
    el.scrollTop = y;
    followEnd.current =
      where === "latest" || (where === "answer" && el.scrollHeight - el.clientHeight - el.scrollTop < 44);
  }
  useLayoutEffect(() => {
    if (waiting.length) queued.current = waiting.at(-1)?.id;
    if (!running && queued.current && turns.some((t) => t.id === queued.current)) {
      queued.current = undefined;
      scroll("answer");
    }
    const changed = notice !== previousNotice.current;
    previousNotice.current = notice;
    if (changed && notice && card.current && flow.current && !problem) {
      const rect = card.current.getBoundingClientRect(),
        viewport = flow.current.getBoundingClientRect();
      if (rect.top < viewport.top || rect.bottom > viewport.bottom) scroll("card");
    }
    const dest = moveAfter.current;
    if (dest && (flow.current || fresh)) {
      scroll(dest);
      moveAfter.current = undefined;
    }
  });
  useEffect(() => {
    const el = flow.current;
    if (!el || running || !turns.length) return;
    const check = () => {
      if (!el.clientHeight) return;
      // Preserve a reader's position when scrolling back, but keep the final reply
      // visible as the keyboard opens, the toolbar wraps or the viewport rotates.
      if (followEnd.current) el.scrollTop = el.scrollHeight;
      measured.current = { height: el.clientHeight, content: el.scrollHeight };
      setAway(el.scrollHeight - el.clientHeight - el.scrollTop > 140);
    };
    const frame = requestAnimationFrame(check);
    const observer = typeof ResizeObserver === "function" ? new ResizeObserver(check) : undefined;
    observer?.observe(el);
    if (el.firstElementChild) observer?.observe(el.firstElementChild);
    return () => {
      cancelAnimationFrame(frame);
      observer?.disconnect();
    };
  }, [running, turns.length]);
  useEffect(() => {
    // A timed replay only displays data that already exists. Live status is driven by the server.
    if (play === undefined || paused || sheets.length) return;
    const timer = setTimeout(() => {
      if (play < 3) setPlay(play + 1);
      else {
        moveAfter.current = "top";
        setPlay(undefined);
      }
    }, 3200);
    return () => clearTimeout(timer);
  }, [play, paused, sheets.length]);
  function replay() {
    if (!w?.analysis) return;
    exit();
    setPaused(false);
    setPlay(0);
    moveAfter.current = "top";
  }
  function finishReplay() {
    moveAfter.current = "top";
    setPlay(undefined);
    setPaused(false);
  }
  function choose(id: string) {
    exit();
    setPlay(undefined);
    s.go("brief", undefined, id);
    moveAfter.current = "card";
  }
  function continueReview() {
    exit();
    setPlay(undefined);
    if (!w) return;
    const next = pending(w)[0];
    if (next) choose(next.id);
    else s.go("results");
  }
  function stageClick(i: number) {
    if (fresh) {
      if (w?.files.chat) {
        show("materials");
        return;
      }
      setAdd(true);
      return;
    }
    if (playing && i < 4) {
      setPlay(i);
      setPaused(true);
      return;
    }
    if (i === 0) show("materials");
    if (i === 1) show("changes");
    if (i === 2) show("risks");
    if (i === 3) continueReview();
    if (i === 4) {
      finishReplay();
      show("report");
    }
  }
  function newChat() {
    exit();
    if (processing) {
      window.open("/", "_blank", "noopener");
      return;
    }
    if (s.hasUnexported) {
      restart();
      return;
    }
    setInitialText("");
    setDraft("");
    setPlay(undefined);
    setAdd(false);
    s.restart();
  }
  function open(id: string) {
    if (id === w?.workspace_id) {
      exit();
      return;
    }
    if (processing) {
      window.open("/?workspace=" + id, "_blank", "noopener");
      exit();
      return;
    }
    if (s.hasUnexported && !window.confirm("还有未导出的处理结果。当前对话会保存在本机，确定切换吗？"))
      return;
    exit();
    setInitialText("");
    void s.open(id);
  }
  async function send(q: string) {
    if (!w || sending || problem?.refresh) return;
    exit();
    if (fresh) {
      setSubmitting(q);
      const ok = await s.analyze([], q);
      if (ok) setInitialText("");
      return;
    }
    if (!q) return;
    if (playing) finishReplay();
    onPosition({ batch: w.batch_id, question: /谁.*跟进|找谁|谁来/.test(q) ? "followups" : "priority" });
    const ok = await post(q);
    if (ok) {
      if (q === draft.trim()) setDraft("");
      const dest = processing ? "latest" : "answer";
      moveAfter.current = dest;
      requestAnimationFrame(() => scroll(dest));
    }
  }
  const feedback =
    journalError || error || notice || (w?.write_in_progress && !processing) ? (
      <>
        {error && <div className={ui("error-box")}>{error}</div>}
        {journalError && (
          <div role="alert" className={ui("alert")}>
            <span>{journalError}</span>
            <button
              className={ui("text")}
              onClick={() => {
                retry();
                s.refresh();
              }}
            >
              刷新
            </button>
          </div>
        )}
        {w?.write_in_progress && !processing && <p role="status">上次操作仍在处理，将自动同步。</p>}
        {notice && (
          <div className={ui("receipt")} role="status">
            <CircleCheck size={15} />
            <span>{notice.message}</span>
            {notice.undo && (
              <button
                disabled={!!mode}
                className={ui("text")}
                onClick={() => s.submit(notice.undo!, { action: "undo" })}
              >
                <Undo2 size={14} />
                撤销
              </button>
            )}
            {notice.undoMerge && (
              <button
                disabled={!!mode}
                className={ui("text")}
                onClick={() => s.undoMerge(notice.undoMerge!)}
              >
                撤销本次合并
              </button>
            )}
            <button className={ui("icon")} onClick={s.dismiss} aria-label="关闭通知">
              <X size={14} />
            </button>
          </div>
        )}
      </>
    ) : null;
  const controls = (
    <InputArea
      s={s}
      followSelected={followSelected}
      show={show}
      help={help}
      onExport={onExport}
      fresh={fresh}
      running={processing}
      text={fresh ? initialText : draft}
      setText={fresh ? setInitialText : setDraft}
      send={send}
      queue={waiting.length}
      showQueue={() => (waiting.length ? scroll("latest") : show("record"))}
      open={add}
      setOpen={setAdd}
      sending={sending}
      latest={turns.at(-1)?.question}
      focused={(turns.at(-1)?.answer ?? journal?.opening)?.focus_id}
      journal={journal}
      jump={away && !!turns.length && !running ? () => scroll("latest") : undefined}
      issue={fresh || running || !!error || !!journalError ? feedback : undefined}
      withdraw={(id) => void post("", id)}
      sendDemo={async () => {
        if (await s.practice(initialText.trim())) setInitialText("");
      }}
    />
  );
  const edit =
    (editor && w?.decisions.find((d) => d.id === editor.d.id && d.origin === "current")) || editor?.d;
  return (
    <>
      <div
        className={ui(
          "paper app",
          running && "running",
          paused && playing && "paused",
          folded && "compact",
        )}
        data-tone={tone}
        data-dialogue={tone}
      >
        <Header s={s} show={show} start={newChat} replay={replay} running={running} />
        {mode === "load" && !w ? (
          <div className={ui("restoring")} role="status">
            <LoaderCircle className="spin" />
            正在恢复工作区
          </div>
        ) : (
          <div className={ui("shell")}>
            <Meter
              s={s}
              playing={playing}
              paused={paused}
              running={running}
              step={step}
              folded={folded}
              fold={() => setFolded(!folded)}
              choose={stageClick}
              show={show}
              count={events}
            />
            <div className={ui("chat-work")} role="main" aria-label="与有据 AI 对话">
              {!fresh && w && (
                <div
                  className={ui("scroll flow conversation")}
                  ref={flow}
                  tabIndex={0}
                  aria-label="对话内容"
                  onScroll={(e) => {
                    const el = e.currentTarget;
                    const gap = el.scrollHeight - el.clientHeight - el.scrollTop;
                    if (
                      measured.current.height === el.clientHeight &&
                      measured.current.content === el.scrollHeight
                    )
                      followEnd.current = gap < 32;
                    setAway(gap > 140);
                  }}
                >
                  <div className={ui("column transcript")}>
                    <div className={ui("sent opening")}>
                      <Chips s={s} show={show} />
                      <button
                        className={ui("bundle")}
                        onClick={() => show("materials")}
                        aria-label="查看两份资料"
                      >
                        <Paperclip size={14} />2 份
                      </button>
                      <div className={ui("bubble")}>
                        {(processing ? submitting : journal?.question) ||
                          journal?.question ||
                          submitting ||
                          (processing && initialText.trim()) ||
                          "今天群聊里有哪些变动和风险？"}
                      </div>
                    </div>
                    {running ? (
                      <Execution
                        w={w}
                        show={show}
                        play={playing}
                        step={step}
                        paused={paused}
                        toggle={() => setPaused(!paused)}
                        stage={stage}
                        restoring={mode !== "analyze"}
                        skipModel={s.savingDeferrals || (!w.new_record_count && !w.changed_records.length)}
                        finish={playing ? finishReplay : mode === "analyze" ? s.stop : () => show("record")}
                      />
                    ) : (
                      <>
                        <First s={s} w={w} journal={journal} show={show} ask={send} />
                        <div ref={card}>
                          {!error && !journalError && feedback}
                          <Approval
                            key={s.active?.id || "done"}
                            w={w}
                            show={show}
                            s={s}
                            choose={choose}
                            finished={!s.focus && !w.counts.pending}
                            edit={(d, mode) => setEditor({ d, mode })}
                          />
                        </div>
                        <div role="log" aria-label="追问与回答">
                          {turns.map((t, index) => (
                            <article
                              className={ui("turn")}
                              key={t.id}
                              ref={index === turns.length - 1 ? latest : undefined}
                            >
                              <div className={ui("sent")}>
                                <div className={ui("bubble")}>{t.question}</div>
                              </div>
                              <AI />
                              {t.answer && (
                                <Reply
                                  w={w}
                                  show={show}
                                  reply={t.answer}
                                  ask={send}
                                  compact
                                  revision={t.revision}
                                  answeredAt={t.answered_at ?? t.at}
                                />
                              )}
                            </article>
                          ))}
                        </div>
                        {followSelected && (
                          <FollowupPicker
                            s={s}
                            w={w}
                            taskId={sending ? undefined : turns.at(-1)?.answer?.focus_id}
                            owner={position?.owner}
                            select={(owner) =>
                              onPosition({ batch: w.batch_id, question: "followups", owner })
                            }
                          />
                        )}
                      </>
                    )}
                    {waiting.length > 0 && (
                      <div className={ui("queue")}>
                        <div>
                          <Clock3 size={15} />
                          核对后回答
                        </div>
                        {waiting.map((t, i) => (
                          <div key={t.id}>
                            <span>{t.question}</span>
                            <button
                              className={ui("icon")}
                              disabled={sending}
                              onClick={() => post("", t.id)}
                              aria-label={"撤回第 " + (i + 1) + " 个问题"}
                            >
                              <X size={14} />
                            </button>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              )}
              {controls}
            </div>
          </div>
        )}
        {sheets.map((sheet, i) =>
          sheet.name === "history" ? (
            <Previous key={i} s={s} open={open} close={close} start={newChat} />
          ) : w ? (
            <Panels
              key={i}
              s={s}
              w={w}
              sheet={sheet}
              show={show}
              close={close}
              exit={exit}
              choose={choose}
              replay={replay}
              onExport={onExport}
              journal={journal}
              running={running}
              ask={send}
              continueReview={continueReview}
            />
          ) : null,
        )}
      </div>
      {editor && w && edit && (
        <Edit
          w={w}
          d={edit}
          busy={!!mode}
          submit={s.submit}
          split={s.split}
          unlink={s.unlink}
          undoMerge={s.undoMerge}
          error={error}
          stale={!!s.problem?.refresh}
          mode={editor.mode}
          close={() => setEditor(undefined)}
        />
      )}
    </>
  );
}
