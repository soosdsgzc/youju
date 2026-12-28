"use client";

import { useState } from "react";
import { CheckCircle2, LoaderCircle, Undo2, X } from "lucide-react";
import { Heading, Modal } from "./Common";
import { Navigation, Footer } from "./Navigation";
import { Intake } from "./Intake";
import { Review } from "./Review";
import { ExportDialog, History as Previous, Results } from "./Results";
import { Followups } from "./Followups";
import { Summary, type BriefPosition } from "./Summary";
import { Metrics } from "./Metrics";
import { ErrorNotice } from "./ErrorNotice";
import { useWorkspace } from "./useWorkspace";
import { Conversation } from "./dialogue/Conversation";
import { Portal, useArea } from "./accounts/Portal";
import { CompanyConsent } from "./dialogue/CompanyConsent";

export default function Workbench() {
  const area = useArea();
  const s = useWorkspace(area === "workbench");
  const { w, mode, view, go, active, taskId, problem, notice } = s;
  const syncing = !!w?.write_in_progress && !problem?.refresh;
  const busy = !!mode || syncing;
  const stale = !!problem?.refresh;
  const analyzing = mode === "analyze";
  const [initialText, setInitialText] = useState("");
  const dialogue = view === "brief" || analyzing || (!w?.analysis && syncing);
  const [panel, setPanel] = useState<"export" | "restart" | "help">();
  const [brief, setBrief] = useState<BriefPosition>();
  const close = () => setPanel(undefined);
  const help = () => setPanel("help");
  const restart = () => setPanel("restart");
  const exportFiles = () => setPanel("export");
  const error = problem && (
    <ErrorNotice
      problem={problem}
      w={w}
      busy={busy}
      refresh={s.refresh}
      clear={s.clearError}
      restart={s.restart}
    />
  );
  const nav = {
    w,
    view,
    go,
    active,
    taskId,
    busy,
    analyzing,
    refresh: s.refresh,
    restart,
    exportFiles,
    help,
  };
  return (
    <>
      {area !== "workbench" && <Portal area={area} s={s} />}
      <div hidden={area !== "workbench"}>
        {dialogue && (
          <Conversation
            key={w?.batch_id ?? "new"}
            s={s}
            error={error}
            help={help}
            restart={restart}
            exportFiles={exportFiles}
            position={brief}
            onPosition={setBrief}
            initialText={initialText}
            setInitialText={setInitialText}
          />
        )}
        {view !== "brief" && (
          <div className="shell" hidden={dialogue}>
            <Navigation key={w?.batch_id ?? "new"} {...nav} />
            <main>
              <div className={"page " + view} aria-busy={busy}>
                {notice && (
                  <div className={s.inlineNotice ? "decision-notice" : "notice"} role="status">
                    {s.inlineNotice && <CheckCircle2 aria-hidden="true" />}
                    <span>{notice.message}</span>
                    {notice.undoMerge ? (
                      <button disabled={busy} onClick={() => s.undoMerge(notice.undoMerge!)}>
                        <Undo2 />
                        撤销本次合并
                      </button>
                    ) : notice.undo ? (
                      <button disabled={busy} onClick={() => s.submit(notice.undo!, { action: "undo" })}>
                        <Undo2 />
                        撤销
                      </button>
                    ) : null}
                    <button className="icon" aria-label="关闭通知" onClick={s.dismiss}>
                      <X />
                    </button>
                  </div>
                )}
                {error}
                {syncing && (
                  <div className="sync-status" role="status">
                    <LoaderCircle className="spin" />
                    <span>工作区正在处理上一次操作。结束后会自动刷新，不会重复提交。</span>
                  </div>
                )}
                {mode === "load" && !w ? (
                  <section role="status" className="restoring">
                    <LoaderCircle className="spin" />
                    正在恢复工作区
                  </section>
                ) : null}
                {/* Keep unsubmitted correction choices when switching views or waiting for the model. */}
                {(!w?.analysis || view === "files") && (
                  <div hidden={analyzing || (mode === "load" && !w) || (view !== "files" && !!w)}>
                    <Intake
                      key={w?.batch_id ?? "new"}
                      w={w}
                      busy={busy}
                      canReplace={s.canReplace}
                      staged={s.staged}
                      choose={s.ingest}
                      choosePair={s.ingestPair}
                      example={() => s.ingest("example")}
                      resume={!w && s.recent ? s.resume : undefined}
                      analyze={async (choices) => {
                        if (await s.analyze(choices, initialText.trim())) setInitialText("");
                      }}
                      go={go}
                      restart={restart}
                      canAnalyze={s.canAnalyze}
                      needsRefresh={!!problem?.refresh}
                      refresh={s.refresh}
                    />
                  </div>
                )}
                {!w || analyzing || view === "files" ? null : view === "findings" ? (
                  <Summary
                    key={w.batch_id}
                    w={w}
                    go={go}
                    busy={busy || stale}
                    position={brief}
                    onPosition={setBrief}
                  />
                ) : view === "review" ? (
                  active ? (
                    <Review
                      key={active.id}
                      w={w}
                      d={active}
                      busy={busy}
                      stale={stale}
                      submit={s.submit}
                      regroup={s.regroup}
                      relationship={s.relationship}
                      split={s.split}
                      unlink={s.unlink}
                      undoMerge={s.undoMerge}
                      go={go}
                      error={error}
                    />
                  ) : (
                    <>
                      <Heading
                        eyebrow="核对清单"
                        title="没有需要改表的建议"
                        sub="可以查看风险提醒、待办与线索，或在结果预览中核对原值。"
                      />
                      <button className="primary" onClick={() => go("results")}>
                        查看结果
                      </button>
                    </>
                  )
                ) : view === "results" ? (
                  <Results
                    w={w}
                    taskId={taskId}
                    go={go}
                    busy={busy || stale}
                    undo={(id) => s.submit(id, { action: "undo" })}
                    exportFiles={exportFiles}
                  />
                ) : view === "history" ? (
                  <Previous w={w} go={go} undoMerge={s.undoMerge} />
                ) : view === "metrics" ? (
                  <Metrics w={w} busy={busy || stale} error={error} saveEffort={s.saveEffort} />
                ) : (
                  <Followups
                    w={w}
                    busy={busy}
                    error={error}
                    go={go}
                    risks={view === "risks"}
                    focus={s.focus}
                    stale={stale}
                    resolve={s.resolve}
                    closeAction={s.closeAction}
                    dismissSuggestion={s.dismissSuggestion}
                    undoMerge={s.undoMerge}
                  />
                )}
              </div>
              {!analyzing && <Footer w={w} go={go} view={view} active={active} help={help} />}
            </main>
          </div>
        )}
        {panel === "export" && w && (
          <ExportDialog
            w={w}
            files={s.files}
            stale={stale}
            generate={s.generate}
            busy={busy}
            error={error}
            close={close}
            next={async () => {
              if (await s.next()) close();
            }}
          />
        )}
        {s.consent && <CompanyConsent s={s} done={() => setInitialText("")} />}
        {panel === "restart" && (
          <Modal title="新建核对" onClose={close}>
            <div className="dialog-body">
              <p>
                {s.hasUnexported && "还有未导出的处理结果。"}
                当前对话会保留在本机，之后可以在「历史对话」里继续。新资料放入独立工作区。
              </p>
            </div>
            <div className="dialog-actions">
              <button className="secondary" onClick={close}>
                取消
              </button>
              <button
                className="primary"
                onClick={() => {
                  setInitialText("");
                  s.restart();
                  close();
                }}
              >
                新建核对
              </button>
            </div>
          </Modal>
        )}
        {panel === "help" && (
          <Modal title="文件格式" onClose={close}>
            <div className="dialog-body">
              <h3>当前任务表</h3>
              <p>
                依次为编号、工作项、责任人、当前安排、截止日、验收条件。上次导出的表可带第七列「核对记录」。
              </p>
              <a className="link" href="/examples/tasks.csv" download="示例任务表.csv">
                下载任务表示例
              </a>
              <h3>本批聊天</h3>
              <p>依次为编号、时间、来源、内容。每条消息使用独立编号，同号更正会在分析前提示。</p>
              <a className="link" href="/examples/chat.csv" download="示例聊天.csv">
                下载聊天示例
              </a>
              <p className="muted">
                请使用 UTF-8 编码的 CSV，单个文件不超过 5
                MB。开始分析时会将必要的任务字段、新消息和相关暂缓依据发送给配置的模型，按用量计费。
              </p>
            </div>
          </Modal>
        )}
      </div>
    </>
  );
}
