import { useEffect, useState } from "react";
import Link from "next/link";
import {
  ArrowRight,
  ArrowUpRight,
  FileCheck2,
  FolderClosed,
  History,
  LoaderCircle,
  ShieldCheck,
  Upload,
} from "lucide-react";
import type { CorrectionChoice, Workspace } from "../lib/api";
import { original, pending, recordKey, states, type View } from "../lib/review";
import { Heading, Modal, Pages, Paper, Quotes, Table } from "./Common";

type Kind = "table" | "chat";
type Props = {
  w: Workspace | null;
  staged?: File;
  canReplace: boolean;
  busy: boolean;
  choose: (type: Kind, file: File) => void;
  choosePair?: (files: File[]) => void;
  example: () => void;
  resume?: () => void;
  analyze: (choices: CorrectionChoice[]) => void;
  canAnalyze?: boolean;
  go: (view: View) => void;
  restart: () => void;
  needsRefresh: boolean;
  refresh: () => void;
};

function ExampleBrief({ keepFiles }: { keepFiles: boolean }) {
  return (
    <Link
      href="/example"
      className="preview-brief"
      target={keepFiles ? "_blank" : undefined}
      rel={keepFiles ? "noopener" : undefined}
    >
      <span>只读示例</span>
      <p>销售承诺 18 日上线，和排期冲突，怎么查证？</p>
      <strong>
        查看完整解读
        {keepFiles ? (
          <>
            <span className="sr-only">（在新标签页打开）</span>
            <ArrowUpRight />
          </>
        ) : (
          <ArrowRight />
        )}
      </strong>
    </Link>
  );
}

function AnalysisTimer() {
  const [elapsed, setElapsed] = useState(0);
  useEffect(() => {
    const start = performance.now();
    // A background tab can throttle intervals. Read the clock instead of counting ticks.
    const update = () => setElapsed(Math.floor((performance.now() - start) / 1000));
    const id = window.setInterval(update, 1000);
    document.addEventListener("visibilitychange", update);
    return () => {
      window.clearInterval(id);
      document.removeEventListener("visibilitychange", update);
    };
  }, []);
  return (
    <span role="timer" aria-live="off" className="analysis-time">
      已等待 {elapsed >= 60 && Math.floor(elapsed / 60) + " 分 "}
      {elapsed % 60} 秒
    </span>
  );
}

export function Waiting({
  w,
  stop,
  savingDeferrals,
}: {
  w: Workspace;
  stop: () => void;
  savingDeferrals?: boolean;
}) {
  const restoring = !w.new_record_count && !w.changed_records.length;
  return (
    <section className="waiting" role="status">
      <Heading
        eyebrow="有据 AI 项目助理"
        title={savingDeferrals ? "正在保存暂缓决定" : restoring ? "正在读取核对记录" : "正在核对这批聊天"}
        sub={
          savingDeferrals
            ? "这批更正全部暂缓，保留原有安排，不调用模型。"
            : restoring
              ? "本批没有新消息，直接沿用已有记录。"
              : "我正在比对任务表和新消息，查找安排变动和说法不一致的地方。原表保持不变。"
        }
      />
      <div className="pulse-track" />
      <p>
        <FileCheck2 />
        已读入 {w.tasks.length} 项任务和 {w.chats.length} 条聊天
      </p>
      <p>
        <LoaderCircle className="spin" />
        {savingDeferrals ? "正在记录暂缓原因" : restoring ? "正在恢复已有结果" : "正在生成核对建议"}
        {!savingDeferrals && !restoring && <AnalysisTimer />}
      </p>
      <button className="secondary" onClick={stop}>
        停止等待
      </button>
      <p className="muted">停止等待后，后端可能仍在处理。可稍后刷新结果。</p>
    </section>
  );
}

export function Intake({
  w,
  staged,
  canReplace,
  busy,
  choose,
  choosePair,
  example,
  resume,
  analyze,
  canAnalyze = true,
  go,
  restart,
  needsRefresh,
  refresh,
}: Props) {
  const [preview, setPreview] = useState<Kind>();
  const [dragOver, setDragOver] = useState<Kind>();
  const [dropIssue, setDropIssue] = useState("");
  const [choices, setChoices] = useState<Record<string, { action?: "adopt" | "defer"; reason: string }>>(
    {},
  );
  const { task_table: table, chat } = w?.files ?? {};
  const analyzed = !!w?.analysis;
  const welcome = !w && !staged;
  const continued = !!w && !w.batch_id.endsWith("-b1");
  const compactHistory = !analyzed && canReplace && !continued;
  const historyLink = w?.history.has_history && (
    <button className="link history-link" onClick={() => go("history")}>
      查看上批记录与暂缓提醒 <ArrowUpRight />
    </button>
  );
  const count = (w?.new_record_count ?? 0) + (w?.changed_records.length ?? 0);
  const choiceFor = (id: string) => (Object.hasOwn(choices, id) ? choices[id] : { reason: "" });
  const ready = !!(
    table &&
    chat &&
    w?.changed_records.every((r) => {
      const c = choiceFor(r.id);
      return c.action === "adopt" || (c.action === "defer" && c.reason.trim().length > 0);
    })
  );
  const correctionChoices: CorrectionChoice[] = (w?.changed_records ?? []).map((r) => {
    const c = choiceFor(r.id);
    return {
      record_id: r.id,
      action: c.action === "defer" ? "defer" : "adopt",
      reason: c.action === "defer" ? c.reason.trim() : undefined,
    };
  });
  const modelCount =
    (w?.new_record_count ?? 0) + correctionChoices.filter((c) => c.action === "adopt").length;
  const acceptFiles = (kind: Kind, files: FileList | null) => {
    if (busy || !files?.length) return;
    setDropIssue("");
    if (files.length === 1) choose(kind, files[0]);
    else if (welcome && choosePair) choosePair(Array.from(files));
    else setDropIssue("这里一次只能放入一份文件。请分别选择任务表和聊天记录。");
  };
  const row = (kind: Kind) => {
    const first = kind === "table",
      title = first ? "当前任务表" : "本批聊天";
    const name = first ? (continued ? "上批交接任务表" : table?.name) : (chat?.name ?? staged?.name);
    const present = first ? !!table : !!chat;
    const replaceable = !analyzed && (canReplace || !present || first);
    const description = first
      ? table
        ? table.task_count + " 项任务 · " + (w?.history.has_history ? "含核对记录" : "六列原表")
        : "六列原表或七列交接表"
      : chat
        ? chat.record_count +
          " 条聊天" +
          (chat.duplicate_count ? " · 合并 " + chat.duplicate_count + " 条重复" : "") +
          (w?.seen_duplicate_count ? " · 已读 " + w.seen_duplicate_count + " 条" : "")
        : staged
          ? "待选择任务表后一起载入"
          : "编号、时间、来源、内容四列";
    return (
      <div
        className={"file-row" + (name ? " selected-file" : "") + (dragOver === kind ? " dragging" : "")}
        onDragOver={(event) => {
          if (!event.dataTransfer.types.includes("Files")) return;
          event.preventDefault();
          event.dataTransfer.dropEffect = replaceable && !busy ? "copy" : "none";
          if (replaceable && !busy) setDragOver(kind);
        }}
        onDragLeave={(event) => {
          if (!(event.relatedTarget instanceof Node && event.currentTarget.contains(event.relatedTarget)))
            setDragOver(undefined);
        }}
        onDrop={(event) => {
          event.preventDefault();
          setDragOver(undefined);
          if (replaceable) acceptFiles(kind, event.dataTransfer.files);
        }}
      >
        <Paper kind={kind} />
        <div className="file-info">
          <div className="file-title">
            <h3>{title}</h3>
            {present && (
              <button className="link" onClick={() => setPreview(kind)}>
                {first ? "预览任务表" : "查看原话"}
                <ArrowUpRight />
              </button>
            )}
          </div>
          <p>
            {name && (
              <span className="filename" title={name}>
                {name.replace(/^青禾/, "有据")}
              </span>
            )}
            <span>{description}</span>
          </p>
        </div>
        {replaceable && (
          <label className="secondary file-button">
            <Upload />
            {present || name ? "更换文件" : "选择文件"}
            <input
              type="file"
              multiple={welcome && !!choosePair}
              disabled={busy}
              accept=".csv,text/csv"
              aria-label={title}
              onChange={(e) => {
                acceptFiles(kind, e.currentTarget.files);
                e.currentTarget.value = "";
              }}
            />
          </label>
        )}
      </div>
    );
  };
  return (
    <>
      {analyzed ? (
        <Heading
          eyebrow="本批文件"
          title="核对所用的文件"
          sub="这里保留了分析时的原始文件。已确认的改动可在结果预览里查看。"
        />
      ) : (
        <Heading
          eyebrow="导入文件"
          tools={
            resume && (
              <button className="link recent" disabled={busy} onClick={resume}>
                <History />
                继续上次核对
              </button>
            )
          }
          title={continued ? "继续核对下一批" : "核对新一批任务"}
          sub={
            continued
              ? "已沿用上批确认后的任务表和核对记录。选择新的聊天文件即可。"
              : "导入任务表和聊天记录，AI 找出变动和分歧。经你确认后再改表。"
          }
        />
      )}
      <div className="file-list">
        {row("table")}
        {row("chat")}
      </div>
      {dropIssue && (
        <p className="drop-issue" role="alert">
          {dropIssue}
        </p>
      )}
      {!w && choosePair && (
        <div className="notes file-notes">
          {staged ? "再选择一份任务表，就可以一起载入。" : "两份 CSV 可一起拖入上方任一区域。"}
        </div>
      )}
      {w && (
        <div className="notes file-notes">
          {w.warnings.map((text, i) =>
            text.includes("任务表只有六列") ? (
              w.history.has_history ? null : (
                <p key={i}>六列表无法还原之前的否决和暂缓提醒。</p>
              )
            ) : (
              <p key={i}>{text}</p>
            ),
          )}
          {!w.history.has_history && !w.warnings.length && <p>六列表无法还原之前的决定和暂缓提醒。</p>}
          {!compactHistory && historyLink}
          {chat &&
            !analyzed &&
            (count === 0 ? (
              <p>本批没有新增记录，将直接恢复已有结果，无需调用模型。</p>
            ) : ready && count > modelCount ? (
              <p>
                本次分析 {modelCount} 条消息，暂缓 {count - modelCount}{" "}
                条更正。暂缓的新版原话不会发送给模型。
              </p>
            ) : (
              <p>
                去重后待分析 {count} 条
                {w.changed_records.length > 0 ? "，含 " + w.changed_records.length + " 条同号更正" : ""}。
              </p>
            ))}
          {!analyzed && chat && !canReplace && (
            <button className="link" onClick={restart}>
              换一组文件重新核对 <ArrowUpRight />
            </button>
          )}
        </div>
      )}
      {!!w?.changed_records.length && !analyzed && (
        <section className="corrections" aria-label="逐条核对同号更正">
          <div className="corrections-head">
            <div>
              <h2>逐条核对同号更正 · {w.changed_records.length} 条</h2>
              <p>
                编号相同，但内容、时间或来源与之前处理过的记录不同。每条请明确选择「采用更正」或「暂缓更正（填写原因）」，未处理前不会开始分析。
              </p>
            </div>
          </div>
          {w.changed_records.map((r, index) => {
            const c = choiceFor(r.id);
            return (
              <article className="correction" key={r.id}>
                <div className="correction-title">
                  <span className="correction-index">{String(index + 1).padStart(2, "0")}</span>
                  <h3>
                    记录 <code>{r.id}</code> 同号更正
                  </h3>
                  <span className={"choice-state " + (c.action ?? "unset")}>
                    {c.action === "adopt" ? "将采用" : c.action === "defer" ? "将暂缓" : "待选择"}
                  </span>
                </div>
                <div className="correction-grid">
                  <div className="correction-side old">
                    <h4>旧决定摘要与可用原话</h4>
                    {r.old_decision_summaries.length > 0 ? (
                      <ul className="old-summaries">
                        {r.old_decision_summaries.map((d, i) => (
                          <li key={(d.id || "") + i}>
                            <span>
                              <code>{d.task_id || "—"}</code> ·{" "}
                              {states[d.state as keyof typeof states] || d.state || "历史决定"}
                            </span>
                            <strong>{d.final_summary || d.summary}</strong>
                            {d.reason && <small>{d.reason}</small>}
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <p className="muted">没有可展示的旧决定摘要（可能此前只登记在其它记录里）。</p>
                    )}
                    {r.old_quote ? (
                      <div className="correction-quote">
                        <div className="quote-meta">
                          <code>{r.id}</code>
                          <strong>{r.old_quote.source}</strong>
                          <span>{r.old_quote.time}</span>
                          <span className="quote-batch">旧版本</span>
                        </div>
                        <p>{r.old_quote.content}</p>
                      </div>
                    ) : (
                      <p className="muted correction-missing">仅存旧决定摘要，无法还原旧原话。</p>
                    )}
                  </div>
                  <div className="correction-side fresh">
                    <h4>本次新内容</h4>
                    <div className="correction-quote">
                      <div className="quote-meta">
                        <code>{r.id} · 更正</code>
                        <strong>{r.new_record.来源}</strong>
                        <span>{r.new_record.时间}</span>
                        <span className="quote-batch">待采用</span>
                      </div>
                      <p>{r.new_record.内容}</p>
                    </div>
                  </div>
                </div>
                <div className="correction-controls">
                  <div className="segmented" role="group" aria-label={`记录 ${r.id} 的处置`}>
                    <button
                      type="button"
                      aria-pressed={c.action === "adopt"}
                      onClick={() =>
                        setChoices({ ...choices, [r.id]: { action: "adopt", reason: c.reason } })
                      }
                    >
                      采用更正
                    </button>
                    <button
                      type="button"
                      aria-pressed={c.action === "defer"}
                      onClick={() =>
                        setChoices({
                          ...choices,
                          [r.id]: { action: "defer", reason: c.reason || "" },
                        })
                      }
                    >
                      暂缓更正
                    </button>
                  </div>
                  <p className="muted">
                    {c.action === "adopt"
                      ? "本次分析会把新内容作为新依据；旧决定保留在对照记录中，不会覆盖其他已确认决定。"
                      : c.action === "defer"
                        ? "暂缓后不采用这次新内容，但会留下更正提醒；必须填写暂缓原因。"
                        : "请二选一。采用后仍由你逐条确认建议；暂缓会让旧决定保持不变并留下提醒。"}
                  </p>
                </div>
                {c.action === "defer" && (
                  <label className="entry correction-reason">
                    暂缓更正原因
                    <textarea
                      rows={2}
                      required
                      placeholder="例如：旧编号新内容还需业务确认，暂不采用"
                      value={c.reason}
                      onChange={(e) =>
                        setChoices({ ...choices, [r.id]: { action: "defer", reason: e.target.value } })
                      }
                    />
                  </label>
                )}
              </article>
            );
          })}
        </section>
      )}
      {!analyzed && (
        <div className="privacy">
          <span>
            <ShieldCheck />
            {!canAnalyze && modelCount
              ? "如需 AI 分析，请联系管理员开通。"
              : ready && !modelCount
                ? count
                  ? "仅在本机保存暂缓决定，不调用模型。"
                  : "本次只读取本机核对记录。"
                : "点「开始分析」才发给模型，按用量计费。"}
          </span>
          <span>UTF-8 CSV · 每份最多 5 MB</span>
        </div>
      )}
      <div className="intake-actions">
        {!w && !staged && (
          <button className="quiet" onClick={example} disabled={busy}>
            <FolderClosed />
            载入示例文件
          </button>
        )}
        {compactHistory && historyLink}
        {needsRefresh && w ? (
          <button className="primary" onClick={refresh} disabled={busy}>
            刷新结果 <ArrowRight />
          </button>
        ) : analyzed && w ? (
          <button
            className="primary"
            onClick={() => go(w.ai_summary ? "brief" : pending(w).length ? "review" : "results")}
          >
            {w.ai_summary ? "查看 AI 解读" : "返回核对台"} <ArrowRight />
          </button>
        ) : (
          <button
            className="primary"
            disabled={!ready || busy || (!canAnalyze && !!modelCount)}
            title={!canAnalyze ? "联系管理员开通 AI 分析" : undefined}
            onClick={() => analyze(correctionChoices)}
          >
            {busy
              ? "正在载入"
              : ready && !count
                ? "查看已有结果"
                : ready && !modelCount
                  ? "保存暂缓决定"
                  : !canAnalyze
                    ? "未开通 AI 分析"
                    : "开始分析"}
            <ArrowRight />
          </button>
        )}
      </div>
      {!analyzed && !continued && <ExampleBrief keepFiles={!welcome} />}
      {preview && w && (
        <Modal
          title={preview === "table" ? "导入的任务表" : "本批聊天原话"}
          wide
          onClose={() => setPreview(undefined)}
        >
          <div className="dialog-body">
            {preview === "table" ? (
              <Table rows={original(w)} />
            ) : (
              <Pages>
                {w.chats.map((r) => (
                  <Quotes key={r.编号} w={w} ids={[recordKey(w, r.编号)]} />
                ))}
              </Pages>
            )}
          </div>
        </Modal>
      )}
    </>
  );
}
