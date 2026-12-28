import { useEffect, useEffectEvent, useRef, useState } from "react";
import {
  api,
  ApiError,
  example,
  sortUploads,
  validateFile,
  type Workspace,
  type Operation,
  type RegroupInput,
  type Files,
  type CorrectionChoice,
  type EffortInput,
} from "../lib/api";
import { conversations, type Resume } from "../lib/conversation";
import { connections, type Delivery } from "../lib/connections";
import { current, pending, type View } from "../lib/review";
import { useAccount } from "./accounts/SessionGate";
import type { Problem } from "./ErrorNotice";

type Position = { view: View; taskId?: string; id?: string };
type Mode =
  | "load"
  | "import"
  | "analyze"
  | "decide"
  | "resolve"
  | "split"
  | "regroup"
  | "relationship"
  | "unlink"
  | "merge"
  | "action"
  | "effort"
  | "export"
  | "next";
type Notice = { message: string; undo?: string; undoMerge?: string };
const initial: Position = { view: "brief" };
function read(key: string) {
  try {
    return localStorage.getItem(key) || "";
  } catch {
    return "";
  }
}
function remember(key: string, value: string) {
  try {
    localStorage.setItem(key, value);
  } catch {
    /* The workspace URL still works. */
  }
}
function landing(w: Workspace): Position {
  if (!w.analysis) return w.changed_records.length ? { view: "files" } : initial;
  if (w.ai_summary) return { view: "brief" };
  const d = pending(w)[0];
  return { view: w.analysis ? (d ? "review" : "results") : "files", taskId: d?.task_id, id: d?.id };
}
function fromURL(w: Workspace): Position {
  const params = new URLSearchParams(location.search);
  if (params.get("workspace") !== w.workspace_id || params.get("batch") !== w.batch_id.split("-b").pop())
    return landing(w);
  const view = params.get("view");
  if (
    !view ||
    !["brief", "findings", "review", "results", "risks", "items", "history", "files", "metrics"].includes(
      view,
    ) ||
    ((view === "review" || view === "findings") && !w.analysis)
  )
    return landing(w);
  return {
    view: view as View,
    id: params.get(view === "items" || view === "risks" ? "focus" : "decision") || undefined,
    taskId: w.tasks[Number(params.get("row") ?? -1)]?.编号,
  };
}
function address(w: Workspace | null, p: Position) {
  const params = new URLSearchParams();
  if (w) {
    params.set("workspace", w.workspace_id);
    params.set("batch", w.batch_id.split("-b").pop()!);
    params.set("view", p.view);
    if (p.id) params.set(p.view === "items" || p.view === "risks" ? "focus" : "decision", p.id);
    if (p.taskId) params.set("row", String(w.tasks.findIndex((t) => t.编号 === p.taskId)));
  }
  return w ? "?" + params : "";
}
function locate(w: Workspace | null, p: Position, last: string, openDelivery = false) {
  if (w) remember(last, w.workspace_id);
  // An import changes both the query and the active page. Commit them together,
  // so a pending URL update cannot put the user back into the inbox.
  const previous = location.href;
  const hash = openDelivery && location.hash === "#inbox" ? "#workbench" : location.hash;
  const changed = hash !== location.hash;
  history.replaceState(null, "", location.pathname + address(w, p) + hash);
  if (changed)
    window.dispatchEvent(new HashChangeEvent("hashchange", { oldURL: previous, newURL: location.href }));
  window.scrollTo(0, 0);
}

export function useWorkspace(visible = true) {
  const account = useAccount();
  const profile = account?.user;
  const ns = profile ? "youju:" + profile.id + ":" : "youju:";
  const last = ns + "last";
  const inflight = (workspace: Workspace) => ns + "analysis:" + workspace.workspace_id;
  const canAnalyze = profile?.can_analyze ?? true;
  const [w, setW] = useState<Workspace | null>(null);
  const [pos, setPos] = useState<Position>(initial);
  const [recent, setRecent] = useState("");
  const [recentEntry, setRecentEntry] = useState<Resume>();
  const [inboxCount, setInboxCount] = useState(0);
  const [problem, setProblem] = useState<Problem>();
  const [notice, setNotice] = useState<Notice>();
  const [mode, setMode] = useState<Mode>();
  const [savingDeferrals, setSavingDeferrals] = useState(false);
  const [table, setTable] = useState<File>();
  const [chat, setChat] = useState<File>();
  const [consent, setConsent] = useState<{
    batch: string;
    revision: number;
    choices: CorrectionChoice[];
    question?: string;
  }>();
  const [files, setFiles] = useState<Files>();
  const lock = useRef(false);
  const controller = useRef<AbortController | null>(null);
  const refetchId = useRef("");
  // Only fetch the account-scoped total for the header. Never prefetch files or source metadata.
  useEffect(() => {
    if (!visible || !profile?.visit) return;
    const controller = new AbortController();
    let lastCheck = 0;
    const check = () => {
      if (document.visibilityState === "hidden" || Date.now() - lastCheck < 10000) return;
      lastCheck = Date.now();
      void connections
        .pending(controller.signal)
        .then(({ pending }) => {
          if (!controller.signal.aborted) setInboxCount(pending);
        })
        .catch(() => {
          if (!controller.signal.aborted) setInboxCount(0);
        });
    };
    check();
    window.addEventListener("focus", check);
    window.addEventListener("online", check);
    document.addEventListener("visibilitychange", check);
    return () => {
      controller.abort();
      window.removeEventListener("focus", check);
      window.removeEventListener("online", check);
      document.removeEventListener("visibilitychange", check);
    };
  }, [visible, profile?.visit, w?.workspace_id, w?.company_sources?.length]);
  const ds = w ? current(w) : [];
  const hasUnexported =
    !!w &&
    !w.exported.available &&
    (ds.some((d) => d.state !== "pending") ||
      (w.actions ?? []).some((a) => a.origin === "current") ||
      (w.deferred_corrections ?? []).some((c) => c.origin === "current") ||
      (w.analysis?.status === "completed" && (w.can_export || w.items.some((i) => i.state === "closed"))) ||
      (w.history.has_history && w.items.some((i) => i.state === "closed") && !w.files.chat));
  useEffect(() => {
    if (!hasUnexported && mode !== "analyze") return;
    const warnOnLeave = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = true;
    };
    window.addEventListener("beforeunload", warnOnLeave);
    return () => window.removeEventListener("beforeunload", warnOnLeave);
  }, [hasUnexported, mode]);
  const active = ds.find((d) => d.id === pos.id) ?? ds.find((d) => d.state === "pending") ?? ds[0];
  const taskId = pos.view === "review" ? active?.task_id : (pos.taskId ?? w?.tasks[0]?.编号);

  function install(data: Workspace | null, p: Position, openDelivery = false) {
    if (data && p.view === "review" && p.id && !current(data).some((d) => d.id === p.id)) {
      // A previously bookmarked suggestion can have been replaced in another tab.
      let id = p.id;
      for (const record of data.regroup_records ?? []) {
        if (record.origin === "history" || !record.replaced_decision_ids.includes(id)) continue;
        id = record.decision_ids[0] ?? id;
      }
      const next =
        current(data).find((d) => d.id === id) ?? pending(data).find((d) => d.task_id === p.taskId);
      p = next ? { view: "review", taskId: next.task_id, id: next.id } : landing(data);
    }
    setW(data);
    setPos(p);
    locate(data, p, last, openDelivery);
    if (data) {
      refetchId.current = data.workspace_id;
      setRecent(data.workspace_id);
      setRecentEntry({
        workspace_id: data.workspace_id,
        batch_seq: data.batch_seq,
        title: data.files.chat?.name ?? data.files.task_table.name,
        project: data.company_sources?.[0]?.project,
        has_chat: !!data.files.chat,
        practice: !!data.practice,
        archived: false,
        exported: data.exported.available,
        analyzed: !!data.analysis,
        pending: data.counts.pending,
      });
    }
  }
  function go(view: View, task?: string, id?: string) {
    if (lock.current) return;
    const d =
      view === "review"
        ? (ds.find((v) => v.id === id) ?? ds.find((v) => v.state === "pending") ?? ds[0])
        : undefined;
    const p = {
      view,
      taskId: task ?? d?.task_id ?? taskId,
      id: view === "risks" || view === "items" || view === "brief" ? id : d?.id,
    };
    setPos(p);
    locate(w, p, last);
    setNotice(undefined);
    if (!problem?.refresh) setProblem(undefined);
  }
  async function run(name: Mode, action: () => Promise<void>) {
    if (w?.write_in_progress && name !== "load") return false;
    if (lock.current || (problem?.refresh && name !== "load" && name !== "import")) return false;
    lock.current = true;
    setMode(name);
    setProblem(undefined);
    setNotice(undefined);
    try {
      await action();
      return true;
    } catch (err) {
      const e = err instanceof ApiError ? err : new ApiError("操作中断，请检查本机服务。");
      if (e.code === "WORKSPACE_BUSY" && w && name !== "load") {
        setW({ ...w, write_in_progress: true });
        return false;
      }
      const stale = e.status === 409 || e.code === "REVISION_CONFLICT";
      const uncertain = ["ABORT", "TIMEOUT", "NETWORK", "OFFLINE", "FORMAT", "SERVER"].includes(e.code);
      const reload = name === "load" || (!!w && (stale || uncertain));
      if (name !== "load") window.scrollTo(0, 0);
      if (w && name === "analyze" && !uncertain) remember(inflight(w), "");
      setProblem({
        message: e.message,
        refresh: reload,
        code: e.code,
        status: e.status,
      });
      return false;
    } finally {
      lock.current = false;
      setMode(undefined);
    }
  }
  async function restore(id = refetchId.current, first = false, checking = false) {
    if (!id) return;
    refetchId.current = id;
    await run("load", async () => {
      const data = await api.get(id);
      if (checking && data.write_in_progress) return;
      const continuing = w && data.batch_id === w.batch_id;
      if (!continuing || data.analysis) {
        setTable(undefined);
        setChat(undefined);
      }
      if (!continuing || w?.revision !== data.revision) setFiles(undefined);
      const screen = first
        ? fromURL(data)
        : continuing && w.analysis === null && data.analysis
          ? landing(data)
          : continuing
            ? pos
            : landing(data);
      install(data, screen);
      if (data.write_in_progress) return;
      if (read(inflight(data)) && !data.analysis) {
        setNotice({
          message:
            data.write_in_progress === false
              ? "上次分析没有生成结果。已保留文件，请核对后再决定是否重新分析。"
              : "暂时没有分析结果。服务端可能仍在处理，请稍后再刷新，避免重复计费。",
        });
      } else {
        remember(inflight(data), "");
        if (!first) setNotice({ message: "已载入最新结果。" });
      }
    });
  }
  // Hash navigation switches sections in this tab. Going back must not restore
  // a stale workspace in the URL, especially after starting a new conversation.
  const alignSection = useEffectEvent(() => {
    if (!profile || (!w && refetchId.current)) return;
    const search = address(w, pos);
    if (location.search !== search)
      history.replaceState(null, "", location.pathname + search + location.hash);
  });
  useEffect(() => {
    const align = () => alignSection();
    window.addEventListener("popstate", align);
    return () => window.removeEventListener("popstate", align);
  }, []);
  const checkWrite = useEffectEvent(() => restore(refetchId.current, false, true));
  useEffect(() => {
    // Poll only the read endpoint. An interrupted POST must never be replayed.
    if (!w?.write_in_progress || mode || problem?.refresh) return;
    const timer = window.setInterval(() => void checkWrite(), 2000);
    return () => window.clearInterval(timer);
  }, [w?.write_in_progress, mode, problem?.refresh]);
  useEffect(() => {
    let cancelled = false;
    queueMicrotask(() => {
      if (cancelled) return;
      const saved = read(last) || (profile?.role === "admin" ? read("youju:last") : "");
      const id = new URLSearchParams(location.search).get("workspace");
      if (profile && !id) {
        // Both the title and the resume action must come from the current account's authorized index.
        void conversations
          .list()
          .then(({ entries }) => {
            if (cancelled || refetchId.current || (read(last) && read(last) !== saved)) return;
            const active = entries.filter((row) => !row.archived);
            const row = active.find((item) => item.workspace_id === saved) ?? active[0];
            if (row) {
              setRecent(row.workspace_id);
              setRecentEntry(row);
            } else if (saved) remember(last, "");
          })
          .catch(() => {
            /* A failed lookup must not reveal a stale shortcut. */
          });
      } else if (!profile) setRecent(saved);
      if (id) void restore(id, true);
    });
    return () => {
      cancelled = true;
    };
    // Bootstrap once. User actions and refreshes load their own revisions.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  // 决定之后会切换到下一项，内联反馈跟随内容保留到下一次操作，避免布局自动上移。
  const inlineNotice =
    (pos.view === "brief" && !!notice?.undo) || pos.view === "review" || pos.view === "results";
  useEffect(() => {
    if (!notice || inlineNotice || (!notice.undo && notice.message.includes("仍在处理"))) return;
    const timer = window.setTimeout(() => setNotice(undefined), 6500);
    return () => window.clearTimeout(timer);
  }, [notice, inlineNotice]);
  function restart() {
    setTable(undefined);
    setChat(undefined);
    setFiles(undefined);
    setNotice(undefined);
    setProblem(undefined);
    refetchId.current = "";
    install(null, initial);
  }
  function ingestPair(files: File[]) {
    if (hasUnexported && !window.confirm("还有未导出结果。原对话会保存在本机，确定用新资料开始吗？"))
      return;
    return run("import", async () => {
      const [t, c] = await sortUploads(files);
      const data = await api.importFiles(t, c);
      setFiles(undefined);
      setTable(t);
      setChat(c);
      install(data, initial);
    });
  }
  function ingest(kind: "table" | "chat" | "example", file?: File) {
    return run("import", async () => {
      if (file) validateFile(file);
      if (
        (kind === "table" || kind === "example") &&
        hasUnexported &&
        !window.confirm("还有未导出的处理结果。请先收藏当前地址或导出文件。确定切换到另一份任务表吗？")
      )
        return;
      const [t, c] =
        kind === "example"
          ? await Promise.all([example("tasks"), example("chat")])
          : [kind === "table" ? file : table, kind === "chat" ? file : chat];
      const source = kind === "chat" && w && !w.files.chat ? w.workspace_id : t;
      if (!source) {
        setChat(c);
        return;
      }
      const data = await api.importFiles(source, c, typeof source === "string" ? w?.revision : undefined);
      setFiles(undefined);
      setTable(t);
      setChat(c);
      install(data, initial);
    });
  }
  function fromInbox(item: Delivery) {
    if (chat && !w) {
      setProblem({ message: "已有待添加的本地聊天，请先移除或配齐任务表。", refresh: false });
      return false;
    }
    return run("import", async () => {
      const data = await connections.open(item, w);
      setFiles(undefined);
      setTable(undefined);
      setChat(undefined);
      install(data, initial, true);
    });
  }
  function practice(question = "") {
    return run("import", async () => {
      const data = await conversations.practice(question);
      setTable(undefined);
      setChat(undefined);
      setFiles(undefined);
      install(data, initial);
    });
  }
  function removeFile(kind: "table" | "chat") {
    if (lock.current || w?.analysis) return;
    if (kind === "table") {
      setTable(undefined);
      refetchId.current = "";
      install(null, initial);
    } else if (table && w) {
      return run("import", async () => {
        const data = await api.importFiles(table);
        setChat(undefined);
        install(data, initial);
      });
    } else if (!w) setChat(undefined);
  }
  function analyze(choices: CorrectionChoice[], question?: string, confirmed = false) {
    if (!w || w.analysis || !w.files.chat) return;
    const needsModel = w.new_record_count > 0 || choices.some((choice) => choice.action === "adopt");
    if (!canAnalyze && needsModel) {
      setProblem({ message: "当前账号只能预览资料，请联系管理员开通 AI 分析。", refresh: false });
      return false;
    }
    if (w.company_sources?.length && needsModel && !confirmed) {
      setConsent({ batch: w.batch_id, revision: w.revision, choices, question });
      return false;
    }
    return run("analyze", async () => {
      setSavingDeferrals(
        !w.new_record_count && !!choices.length && choices.every((c) => c.action === "defer"),
      );
      const control = new AbortController();
      controller.current = control;
      remember(inflight(w), String(w.revision));
      const { preview } = confirmed
        ? await api.analyze(w, choices, control.signal, question, true)
        : await api.analyze(w, choices, control.signal, question);
      remember(inflight(w), "");
      setTable(undefined);
      setChat(undefined);
      install(preview, landing(preview));
    });
  }
  async function submit(id: string, op: Operation) {
    if (!w) return false;
    return run("decide", async () => {
      const result = await api.decide(w, id, op);
      const data = result.preview;
      const task = w.decisions.find((d) => d.id === id)?.task_id;
      const todo = pending(data);
      const next =
        op.action === "undo"
          ? todo.find((d) => d.id === id)
          : (todo.find((d) => d.task_id === task) ?? todo[0]);
      setFiles(undefined);
      install(
        data,
        pos.view === "brief"
          ? { view: "brief", id: next?.id }
          : next
            ? { view: "review", taskId: next.task_id, id: next.id }
            : { view: "results", taskId: task },
      );
      const message = {
        confirm: "已确认，任务表已更新",
        modify: "修改已保存",
        defer: "已暂缓，保留原值",
        reject: "已否决，保留原值",
        undo: "已撤销，回到待处理",
      }[op.action];
      setNotice({
        message: result.merged_into ? "已合并到原暂缓提醒" : message,
        undo: op.action === "undo" || result.merged_into ? undefined : id,
        undoMerge: result.merged_into,
      });
    });
  }
  async function regroup(input: RegroupInput) {
    if (!w) return false;
    return run("regroup", async () => {
      const { preview, decision_ids: ids } = await api.regroup(w, input);
      const next = pending(preview).find((d) => d.id === ids[0]);
      if (!next) throw new ApiError("未找到调整后的建议，请刷新工作区核对结果。", "FORMAT");
      setFiles(undefined);
      install(preview, { view: "review", taskId: next.task_id, id: next.id });
      const action = ids.length === 1 ? "合并为 1 条" : "调整为 " + ids.length + " 条";
      setNotice({ message: "已" + action + "待处理建议，任务表未改动。" });
    });
  }
  async function relationship(id: string, target: string | null, reason?: string) {
    if (!w) return false;
    return run("relationship", async () => {
      const { preview } = await api.relationship(w, id, target, reason);
      const next = pending(preview).find((d) => d.id === id);
      if (!next || (next.related_decision_id ?? null) !== target)
        throw new ApiError("提醒关联与请求不符，请刷新工作区查看。", "FORMAT");
      setFiles(undefined);
      install(preview, { view: "review", taskId: next.task_id, id });
      setNotice({
        message: target ? "已关联 " + target + "，未收起任何提醒。" : "已解除关联，原提醒继续保留。",
      });
    });
  }
  async function split(id: string, groups: string[][], reason?: string) {
    if (!w) return false;
    return run("split", async () => {
      const source = w.decisions.find((d) => d.id === id);
      const task = source?.task_id;
      const summaries = groups.map(
        (group) =>
          source?.changes
            .filter((c) => group.includes(c.field))
            .map((c) => c.field + "改为“" + c.proposed + "”")
            .join("，") || group.join("、"),
      );
      const result = await api.split(w, id, groups, reason, summaries);
      const created = result.preview.decisions.filter(
        (d) => d.origin === "current" && (d.id === id || d.split_from === id),
      );
      setFiles(undefined);
      install(result.preview, {
        view: "review",
        taskId: task,
        id: created[0]?.id ?? pending(result.preview)[0]?.id,
      });
      setNotice({
        message: `已分开为 ${groups.length} 条建议，可分别确认、暂缓、否决或修改；原证据和理由已保留。`,
      });
    });
  }
  async function unlink(id: string, reason?: string) {
    if (!w) return false;
    return run("unlink", async () => {
      const result = await api.unlink(w, id, reason);
      const task = w.decisions.find((d) => d.id === id)?.task_id;
      setFiles(undefined);
      install(result.preview, { view: "review", taskId: task, id });
      setNotice({ message: "已解除旧提醒关联；旧提醒继续保留，不会被这条决定收起。" });
    });
  }
  async function undoMerge(reminderId: string) {
    if (!w) return false;
    return run("merge", async () => {
      const result = await api.undoMerge(w, reminderId);
      const restored = result.preview.decisions.find(
        (d) => d.origin === "current" && d.state === "pending" && d.related_decision_id === reminderId,
      );
      setFiles(undefined);
      install(
        result.preview,
        restored ? { view: "review", taskId: restored.task_id, id: restored.id } : { view: "history" },
      );
      setNotice({ message: "已撤销本次合并：原暂缓提醒已恢复，原建议回到待处理。" });
    });
  }
  async function closeAction(id: string, value: string, refs: string[]) {
    if (!w) return false;
    return run("action", async () => {
      const result = await api.closeAction(w, id, value, refs);
      setFiles(undefined);
      setW(result.preview);
      setNotice({ message: "已记录处理结果，跟进动作已收起；下一批不再催办。" });
    });
  }
  async function dismissSuggestion(actionId: string) {
    if (!w) return false;
    return run("action", async () => {
      const result = await api.dismissSuggestion(w, actionId);
      setFiles(undefined);
      setW(result.preview);
      setNotice({ message: "已暂不收起这条建议；跟进动作仍保留。" });
    });
  }
  async function saveEffort(effort: EffortInput) {
    if (!w) return false;
    return run("effort", async () => {
      const result = await api.saveEffort(w, effort);
      setW(result.preview);
      setNotice({ message: "人时对比已保存到本批记录。" });
    });
  }
  async function resolve(id: string, value: string, refs: string[]) {
    if (!w) return false;
    return run("resolve", async () => {
      const result = await api.close(w, id, value, refs);
      setFiles(undefined);
      setW(result.preview);
      setNotice({ message: "已记录处理结果，事项已收起。" });
    });
  }
  function generate() {
    if (!w?.can_export) return;
    return run("export", async () => {
      const data = await api.export(w);
      setW(data.preview);
      setFiles(data.files);
    });
  }
  async function next() {
    if (!w?.exported.available || w.exported.snapshot_revision !== w.revision) return false;
    return run("next", async () => {
      const data = await api.next(w);
      setTable(undefined);
      setChat(undefined);
      setFiles(undefined);
      install(data, initial);
    });
  }
  return {
    w,
    mode,
    savingDeferrals,
    view: pos.view,
    focus: pos.id,
    taskId,
    active,
    staged: chat,
    canReplace: !!table,
    canAnalyze,
    member: profile?.role === "member",
    files,
    problem,
    notice,
    inlineNotice,
    recent,
    recentEntry,
    inboxCount,
    dismiss: () => setNotice(undefined),
    clearError: () => setProblem(undefined),
    go,
    refresh: () => restore(),
    resume: () => restore(recent),
    open: (id: string) => restore(id),
    hasUnexported,
    fromInbox,
    consent,
    cancelConsent: () => setConsent(undefined),
    confirmConsent: () => {
      setConsent(undefined);
      if (!consent || consent.batch !== w?.batch_id || consent.revision !== w.revision) return false;
      return analyze(consent.choices, consent.question, true);
    },
    practice,
    removeFile,
    restart,
    ingest,
    ingestPair,
    analyze,
    stop: () => controller.current?.abort(),
    submit,
    resolve,
    regroup,
    relationship,
    split,
    unlink,
    undoMerge,
    closeAction,
    dismissSuggestion,
    saveEffort,
    generate,
    next,
  };
}
