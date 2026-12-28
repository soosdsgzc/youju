import { useMemo, useState, type ReactNode } from "react";
import { ArrowRight, Check, ChevronRight, Download, FileText, RotateCcw, Table2, Undo2 } from "lucide-react";
import { download, MAX_UPLOAD_BYTES, type Decision, type Files, type Workspace } from "../lib/api";
import { current, finalTitle, isWritten, label, openActions, states, summaryOf } from "../lib/review";
import { Heading, Modal, Paper, Quotes, Table } from "./Common";
import { AdjustmentHistory, GroupingHistory } from "./AdjustmentHistory";
import { Mark, type Navigate } from "./Navigation";

export function Past({ w, decisions }: { w: Workspace; decisions: Decision[] }) {
  return (
    <>
      {decisions.map((d) => (
        <details className="fold" key={d.id}>
          <summary>
            <code>{d.task_id}</code>　{d.resolved_by ? "已收起" : states[d.state]} ·{" "}
            {isWritten(d) ? finalTitle(d) : d.summary}
          </summary>
          {d.changes.map((c) => (
            <p key={c.field}>
              {c.field}　{c.before} → {isWritten(d) ? c.after : c.proposed}
              {!isWritten(d) && "（未写入）"}
            </p>
          ))}
          {isWritten(d) && d.final_summary && d.final_summary !== d.summary && (
            <p className="muted">对照记录 · AI 原建议　{d.summary}</p>
          )}
          {d.reason && <p>原因　{d.reason.replace(/。；/g, "。")}</p>}
          <AdjustmentHistory d={d} />
          {d.reason_history?.map((v) => (
            <p key={v}>此前　{v}</p>
          ))}
          <Quotes w={w} ids={d.evidence_ids} />
        </details>
      ))}
    </>
  );
}

export function History({
  w,
  go,
  undoMerge,
}: {
  w: Workspace;
  go: Navigate;
  undoMerge?: (reminderId: string) => Promise<boolean>;
}) {
  const history = w.decisions.filter((d) => d.origin === "history");
  const live = history.filter((d) => d.state === "deferred" && !d.resolved_by);
  const merges = w.merges ?? [];
  const deferredCorrections = w.deferred_corrections ?? [];
  return (
    <>
      <Heading
        eyebrow="历史记录"
        title={w.history.has_history ? "从上批带来的决定" : "本批分组记录"}
        sub={"已核对 " + w.history.seen_count + " 条记录。历史决定只读，新依据会在本批单独核对。"}
      />
      <h3>暂缓提醒 · {live.length}</h3>
      {live.length ? (
        live.map((d) => {
          const merge = merges.find((m) => m.reminder_id === d.id);
          return (
            <div key={d.id}>
              <Past w={w} decisions={[d]} />
              {merge && (
                <button className="secondary" disabled={!undoMerge} onClick={() => undoMerge?.(d.id)}>
                  <RotateCcw />
                  撤销本次合并（恢复原建议）
                </button>
              )}
            </div>
          );
        })
      ) : (
        <p className="notes">暂无暂缓提醒。</p>
      )}
      {deferredCorrections.length > 0 && (
        <>
          <h3>暂缓的更正 · {deferredCorrections.length}</h3>
          {deferredCorrections.map((c) => (
            <article className="detail" key={(c.origin ?? "") + c.record_id}>
              <div className="eyebrow">
                同号更正 · 暂缓　<code>{c.record_id}</code>
              </div>
              <h3>{c.reason}</h3>
              <p className="muted">新内容暂未采用，旧决定保持原样；旧提醒/暂缓状态仍保留。</p>
              <div className="correction-grid">
                <div className="correction-side old">
                  <h4>旧版本</h4>
                  {c.old_quote ? (
                    <Quotes w={w} ids={[c.record_id]} />
                  ) : (
                    <p className="muted">仅存旧指纹，未载入旧原话。</p>
                  )}
                </div>
                <div className="correction-side fresh">
                  <h4>暂缓的新内容</h4>
                  <Quotes w={w} ids={[c.evidence_key]} />
                </div>
              </div>
            </article>
          ))}
        </>
      )}
      <GroupingHistory w={w} />
      <h3>其他决定 · {history.length - live.length}</h3>
      <Past w={w} decisions={history.filter((d) => !live.includes(d))} />
      <details className="fold">
        <summary>此前未改动的任务</summary>
        {w.unchanged
          .filter((u) => u.origin === "history")
          .map((u, i) => (
            <div key={i}>
              <p>
                {u.task_id}　{u.reason}
              </p>
              <Quotes w={w} ids={u.evidence_ids} />
            </div>
          ))}
      </details>
      <div className="controls">
        <button className="quiet" onClick={() => go("risks")}>
          风险提醒 <ChevronRight />
        </button>
        <button className="quiet" onClick={() => go("items")}>
          待办与线索 <ChevronRight />
        </button>
        <button className="secondary" onClick={() => go(w.analysis ? "results" : "files")}>
          {w.analysis ? "返回结果" : "继续导入"}
        </button>
      </div>
    </>
  );
}

export function Results({
  w,
  taskId,
  go,
  busy,
  undo,
  exportFiles,
}: {
  w: Workspace;
  taskId?: string;
  go: Navigate;
  busy: boolean;
  undo: (id: string) => void;
  exportFiles: () => void;
}) {
  const [overlay, setOverlay] = useState<"table" | "note">();
  const task = w.tasks.find((t) => t.编号 === taskId) ?? w.tasks[0];
  const ds = current(w);
  const changes = ds
    .filter(isWritten)
    .flatMap((d) => d.changes.filter((c) => c.before !== c.after).map((c) => ({ ...c, id: d.task_id })));
  const selected = ds.filter((d) => d.task_id === task.编号);
  const historical = w.decisions.filter((d) => d.origin === "history" && d.task_id === task.编号);
  const unchanged = w.unchanged.filter((u) => u.origin === "current" && u.task_id === task.编号);
  const open = w.items.filter((i) => i.state === "open").length;
  const openActionCount = openActions(w).length;
  const corrections = (w.deferred_corrections ?? []).filter((c) => c.origin === "current");
  const summary = summaryOf(w);
  const risk = w.risks.filter((r) => r.origin === "current");
  const title = !w.analysis
    ? "当前工作清单"
    : w.analysis.status === "skipped"
      ? summary.no_change_work
        ? "本批无需改表"
        : "本批没有新增记录"
      : w.counts.pending
        ? "还有 " + w.counts.pending + " 条建议待处理"
        : !ds.length && summary.no_change_work
          ? "本批无需改表"
          : "本批核对完成";
  const sub = !w.analysis
    ? "这里展示当前载入的任务表。请先在本批文件中核对聊天记录，再准备导出。"
    : w.analysis.status === "skipped"
      ? (corrections.length ? "已暂缓 " + corrections.length + " 条更正，原值不变。" : "沿用已有核对记录。") +
        (summary.skipped_duplicate_count ? "跳过 " + summary.skipped_duplicate_count + " 条重复消息。" : "") +
        "本批未调用模型，之前的决定和跟进均已保留。"
      : !ds.length && !changes.length
        ? summary.open_followups
          ? `本批没有改表建议；仍有 ${summary.open_followups} 项跟进事项，原表的 ${w.tasks.length} 项任务全部保留原值。`
          : `本批没有改表建议；原表的 ${w.tasks.length} 项任务全部保留原值，可以直接准备导出。`
        : "本批已更新 " + changes.length + " 个字段。原表的 " + w.tasks.length + " 项任务都已保留。";
  return (
    <div className="results">
      <Heading
        eyebrow={
          <>
            <span>结果预览</span>
            <b>
              <code>{task.编号}</code>
              {task.工作项}
            </b>
          </>
        }
        title={title}
        sub={sub}
      />
      <button className="secondary note-top" onClick={() => setOverlay("note")}>
        <FileText />
        交接说明
      </button>
      <dl className="task-preview">
        {(["责任人", "截止日", "当前安排", "验收条件"] as const).map((field) => {
          const update = changes.find((c) => c.id === task.编号 && c.field === field);
          return (
            <div key={field}>
              <dt>{field}</dt>
              <dd>{task[field] || "—"}</dd>
              {update && (
                <span>
                  <Check />
                  已更新
                </span>
              )}
            </div>
          );
        })}
      </dl>
      {selected.length > 0 && (
        <>
          <h3>
            本次决定 <code>{task.编号}</code>
          </h3>
          {selected.map((d) => (
            <div key={d.id} className="decision-row">
              <button onClick={() => go("review", d.task_id, d.id)}>
                <Mark state={d.state} />
                <b>{label(d)}</b>
                <code>{d.evidence_ids.map((id) => id.replace(/@[a-f0-9]{12}$/, "（更正）")).join("、")}</code>
                <span className={isWritten(d) ? "green" : d.state === "deferred" ? "amber" : ""}>
                  {states[d.state]}
                </span>
                <span>
                  {d.state === "pending"
                    ? d.summary
                    : isWritten(d)
                      ? d.changes.map((c) => c.field + "改为" + c.after).join("，")
                      : d.reason}
                </span>
              </button>
              {d.state !== "pending" ? (
                <button
                  className="quiet"
                  aria-label={"撤销" + label(d)}
                  disabled={busy}
                  onClick={() => undo(d.id)}
                >
                  <Undo2 />
                  撤销
                </button>
              ) : (
                <button className="quiet" onClick={() => go("review", d.task_id, d.id)}>
                  核对
                  <ChevronRight />
                </button>
              )}
            </div>
          ))}
        </>
      )}
      {!selected.length && !unchanged.length && <p className="notes">这项任务本批没有改表建议。</p>}
      {unchanged.map((u, i) => (
        <details className="fold" key={i}>
          <summary>为什么不改这项任务</summary>
          <p>{u.reason}</p>
          <Quotes w={w} ids={u.evidence_ids} />
        </details>
      ))}
      {historical.length > 0 && (
        <details className="fold">
          <summary>这项任务的历史记录 · {historical.length}</summary>
          <Past w={w} decisions={historical} />
        </details>
      )}
      <div className="controls">
        <button className="quiet" onClick={() => setOverlay("table")}>
          <Table2 />
          查看完整任务表
        </button>
        {w.can_export ? (
          <button className="primary" disabled={busy} onClick={exportFiles}>
            {w.exported.available ? "查看导出文件" : "准备导出"}
            <ArrowRight />
          </button>
        ) : (
          <button className="primary" onClick={() => go(w.analysis ? "review" : "files")}>
            {w.analysis ? "继续核对" : "继续导入"}
            <ArrowRight />
          </button>
        )}
      </div>
      {!w.can_export && (
        <p className="muted">
          {w.counts.pending ? "处理完全部建议后才能导出。" : "请先分析聊天记录再导出。"}
        </p>
      )}
      {overlay && (
        <Modal
          title={overlay === "table" ? "完整任务表" : "交接说明预览"}
          wide
          onClose={() => setOverlay(undefined)}
        >
          <div className="dialog-body">
            {overlay === "table" ? (
              <>
                <p className="muted">绿色表示本批已生效的改动。导出时会额外包含第七列「核对记录」。</p>
                <Table w={w} rows={w.tasks} />
              </>
            ) : (
              <>
                <p>
                  本批共 {w.tasks.length} 项任务，更新 {changes.length} 个字段，暂缓改表建议{" "}
                  {w.counts.deferred} 条，待处理 {w.counts.pending} 条，未收起跟进动作 {openActionCount} 条。
                </p>
                <Past w={w} decisions={ds} />
                {corrections.length > 0 && (
                  <>
                    <h3>本批暂缓的更正 · {corrections.length}</h3>
                    {corrections.map((c) => (
                      <p key={c.evidence_key}>
                        <code>{c.record_id}</code>　{c.reason}
                      </p>
                    ))}
                  </>
                )}
                <h3>上批未结提醒</h3>
                <Past
                  w={w}
                  decisions={w.decisions.filter(
                    (d) => d.origin === "history" && d.state === "deferred" && !d.resolved_by,
                  )}
                />
                <h3>风险提醒 · {risk.length}</h3>
                {risk.map((r) => (
                  <p key={r.id}>
                    {r.summary}　{r.next_action}
                  </p>
                ))}
                <h3>跟进动作 · {openActionCount}</h3>
                {openActions(w).map((a) => (
                  <p key={a.id}>
                    {a.summary}　跟进人 {a.owner || "未定"} · 时间 {a.due || "未定"}
                  </p>
                ))}
                <h3>待办与线索 · {open}</h3>
                {w.items
                  .filter((i) => i.state === "open")
                  .map((i) => (
                    <p key={i.id}>{i.summary}</p>
                  ))}
                <p className="muted">以上为当前工作区摘要。确认导出后可查看完整的 Markdown 文件。</p>
              </>
            )}
          </div>
        </Modal>
      )}
    </div>
  );
}

export function ExportDialog({
  w,
  files,
  busy,
  error,
  stale,
  close,
  generate,
  next,
}: {
  w: Workspace;
  files?: Files;
  busy: boolean;
  error: ReactNode;
  stale?: boolean;
  close: () => void;
  generate: () => void;
  next: () => void;
}) {
  const [saved, setSaved] = useState(false);
  const [show, setShow] = useState(false);
  const tooLarge = useMemo(
    () => !!files && new Blob([files.task_table.content]).size > MAX_UPLOAD_BYTES,
    [files],
  );
  const reusable = w.exported.available && w.exported.snapshot_revision === w.revision;
  return (
    <Modal
      title={files ? "交接文件已生成" : reusable ? "重新获取交接文件" : "准备导出"}
      blocked={busy}
      onClose={close}
    >
      <div className="dialog-body">
        <p>共 {w.tasks.length} 项任务。两份文件可能包含聊天原话和人工意见，请只交给获准查看的人。</p>
        {(["task_table", "change_note"] as const).map((key) => (
          <div className="file-row" key={key}>
            <Paper kind={key === "task_table" ? "table" : "note"} />
            <div className="file-info">
              <h3>{key === "task_table" ? "任务核对表" : "变更说明"}</h3>
              <p>{key === "task_table" ? "七列 CSV · 含核对记录" : "Markdown · 便于交接与核查"}</p>
            </div>
            {files && (
              <button className="secondary" disabled={busy || stale} onClick={() => download(files[key])}>
                <Download />
                {key === "task_table" ? "下载 CSV" : "下载说明"}
              </button>
            )}
          </div>
        ))}
        {files && (
          <>
            {tooLarge && (
              <p className="issue" role="alert">
                任务表已超过 5 MB，下载后无法直接重新导入。请保存文件后从这里点「继续下一批」，保留完整记录。
              </p>
            )}
            <button className="link" onClick={() => setShow(!show)}>
              {show ? "收起" : "查看"}完整说明
            </button>
            {show && <pre>{files.change_note.content}</pre>}
            <label className="check">
              <input type="checkbox" checked={saved} onChange={(e) => setSaved(e.target.checked)} />
              已保存需要的文件。下一批会清空本批聊天并保留核对记录。
            </label>
          </>
        )}
        {!w.can_export && <p role="alert">工作区已有新变化，请先完成剩余核对。</p>}
        {error}
      </div>
      <div className="dialog-actions">
        <button className="secondary" disabled={busy} onClick={close}>
          {files ? "关闭" : "取消"}
        </button>
        {files ? (
          <button className="primary" disabled={!saved || !reusable || busy || stale} onClick={next}>
            继续下一批 <ArrowRight />
          </button>
        ) : (
          <button className="primary" disabled={!w.can_export || busy || stale} onClick={generate}>
            {busy ? "正在生成" : reusable ? "获取原文件" : "确认导出"}
          </button>
        )}
      </div>
    </Modal>
  );
}
