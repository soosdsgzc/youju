import { z } from "zod";

export const columns = ["编号", "工作项", "责任人", "当前安排", "截止日", "验收条件"] as const;
const str = z.string(),
  strings = str.array(),
  count = z.number().int().nonnegative(),
  num = z.number();
const quoted = z.object({ time: str, source: str, content: str, batch: str.optional() });
const task = z.object({ 编号: str, 工作项: str, 责任人: str, 当前安排: str, 截止日: str, 验收条件: str });
const chat = z.object({ 编号: str, 时间: str, 来源: str, 内容: str });
const source = { origin: z.enum(["current", "history"]), evidence_ids: strings };
const identified = { ...source, id: str, summary: str };
const relationshipEntry = z.object({
  at: str,
  action: z.enum(["link", "reassign", "unlink", "keep"]),
  from_related_decision_id: str.nullish(),
  to_related_decision_id: str.nullish(),
  reason: str,
  removed_evidence_ids: strings.optional(),
});
const regroupRecord = z.object({
  id: str,
  batch_id: str.optional(),
  created_at: str.optional(),
  origin: source.origin.optional(),
  reason: str.optional(),
  replaced_decision_ids: strings,
  decision_ids: strings,
  groups: z.array(
    z.object({
      decision_id: str,
      summary: str,
      fields: strings,
      evidence_ids: strings,
      related_decision_id: str.nullish(),
    }),
  ),
  source_decisions: z.array(
    z.object({
      id: str,
      task_id: str,
      summary: str,
      // Imported source snapshots omit state. Live decisions below still require it.
      state: str.optional(),
      evidence_ids: strings,
      ai_reason: str.optional(),
      reason: str.optional(),
      related_decision_id: str.nullish(),
      adjustment_reason: str.optional(),
      regroup_reason: str.optional(),
    }),
  ),
});
const change = z.object({
  field: str,
  before: str,
  proposed: str,
  after: str,
  evidence_ids: strings.optional(),
});
const decision = z.object({
  ...identified,
  task_id: str,
  state: z.enum(["pending", "confirmed", "modified", "rejected", "deferred"]),
  changes: change.array(),
  reason: str,
  ai_reason: str.optional(),
  edited: z.record(str, str).optional(),
  uncertain_points: strings.optional(),
  related_decision_id: str.optional(),
  resolved_by: str.optional(),
  requires_acceptance_confirmation: z.boolean().optional(),
  acceptance_claim: z.boolean().optional(),
  resolved_reminders: strings.optional(),
  reason_history: strings.optional(),
  final_summary: str.optional(),
  adjustment_reason: str.optional(),
  regroup_from: strings.optional(),
  regroup_reason: str.optional(),
  relationship_reason: str.optional(),
  relationship_history: relationshipEntry.array().optional(),
  split_from: str.optional(),
  unlinked_reminder_id: str.optional(),
  unlinked_reason: str.optional(),
});
const item = z.object({
  ...identified,
  kind: z.enum(["to_create", "to_verify"]),
  state: z.enum(["open", "closed"]),
  owner: str.optional(),
  due: str.optional(),
  questions: strings.optional(),
  reason: str.optional(),
  resolution: str.optional(),
  resolution_evidence_ids: strings.optional(),
});
const action = z.object({
  id: str,
  task_id: str.nullish(),
  summary: str,
  owner: str,
  due: str,
  evidence_ids: strings,
  state: z.enum(["open", "closed"]),
  origin: z.enum(["current", "history"]).optional(),
  reason: str.optional(),
  resolution: str.optional(),
  resolution_evidence_ids: strings.optional(),
  closed_revision: count.optional(),
});
const actionSuggestion = z.object({
  id: str,
  action_id: str,
  task_id: str.nullish(),
  action_summary: str,
  resolution: str,
  evidence_ids: strings,
  reason: str.optional(),
  origin: z.enum(["current", "history"]).optional(),
});
const deferredCorrection = z.object({
  record_id: str,
  evidence_key: str,
  new_fingerprint: str,
  old_fingerprints: strings,
  reason: str,
  state: z.literal("deferred"),
  old_quote: quoted.optional(),
  batch_id: str.optional(),
  origin: z.enum(["current", "history"]).optional(),
});
const oldDecisionSummary = z.object({
  id: z.string().nullable().optional(),
  task_id: z.string().nullable().optional(),
  state: str.optional(),
  summary: str,
  final_summary: str.optional(),
  reason: str.optional(),
  origin: str.optional(),
});
const aiSummary = z.object({
  checked_message_count: count,
  new_record_count: count,
  skipped_duplicate_count: count,
  file_duplicate_count: count,
  seen_duplicate_count: count,
  pending_decisions: count,
  decided_count: count,
  decision_count: count,
  involved_fields: strings,
  followup_people: strings,
  open_actions: count,
  open_items: count,
  open_risks: count,
  active_reminders: count,
  deferred_corrections: count,
  open_followups: count,
  has_change_suggestions: z.boolean(),
  no_change_work: z.boolean(),
  unmentioned_task_ids: strings,
  headline: str,
});
const effortRecord = z.object({
  id: str,
  batch_id: str,
  batch_seq: count,
  saved_at: str,
  quality_passed: z.boolean(),
  quality_note: str,
  notes: str.optional(),
  manual_minutes: z.record(str, num),
  tool_minutes: z.record(str, num),
  manual_total: num,
  tool_total: num,
  net_saved: num.nullable(),
});
const batchMetrics = z.object({
  batch_id: str,
  batch_seq: count,
  exported_at: str.nullish().optional(),
  continued_at: str.optional(),
  direct_adopted: count,
  modified: count,
  rejected: count,
  deferred: count,
  pending: count,
  changed_fields: count,
  file_duplicate_count: count,
  seen_duplicate_count: count,
  duplicate_skipped: count,
  message_count: count,
  model_calls: count,
  retries: count,
  duration_ms: count,
  input_tokens: count.nullable(),
  output_tokens: count.nullable(),
  cost: num.nullable(),
  failures: count,
});
const analysisRun = z.object({
  id: str,
  batch_id: str,
  batch_seq: count,
  timestamp: str,
  status: z.enum(["success", "failed"]),
  model: str,
  prompt_version: str,
  calls: count,
  retries: count,
  duration_ms: count,
  input_tokens: count.nullable(),
  output_tokens: count.nullable(),
  cost: num.nullable(),
  error_code: str.nullable().optional(),
  new_record_count: count.optional(),
  duplicate_count: count.optional(),
});
const metrics = z.object({
  current_batch: batchMetrics,
  history_batches: batchMetrics.array(),
  totals: z.object({
    direct_adopted: count,
    modified: count,
    rejected: count,
    deferred: count,
    changed_fields: count,
    duplicate_skipped: count,
    model_calls: count,
    retries: count,
    duration_ms: count,
    failures: count,
    input_tokens: count.nullable(),
    output_tokens: count.nullable(),
    cost: num.nullable(),
  }),
  analysis_runs: analysisRun.array().optional(),
  effort: effortRecord.array(),
});
export const preview = z.object({
  workspace_id: str.regex(/^ws_[a-f\d]+$/),
  batch_id: str,
  batch_seq: count.optional().default(1),
  revision: count.positive(),
  write_in_progress: z.boolean().optional(),
  practice: z.boolean().optional(),
  company_sources: z
    .array(
      z.object({
        receipt_id: str,
        name: str,
        project: str,
        reference: str,
        sample: z.boolean(),
        has_tasks: z.boolean(),
        has_messages: z.boolean(),
        batch_seq: count.positive(),
      }),
    )
    .optional(),
  activity: z.array(z.object({ at: str, revision: count, text: str, evidence_ids: strings })).optional(),
  files: z.object({
    task_table: z.object({ name: str, task_count: count }),
    chat: z
      .object({
        name: str,
        record_count: count,
        duplicate_count: count,
        raw_record_count: count,
      })
      .nullable(),
  }),
  columns: z.object({ task_table: strings, chat: strings }),
  tasks: task.array(),
  chats: chat.array(),
  chat_duplicate_count: count,
  seen_duplicate_count: count,
  new_record_count: count,
  changed_records: z
    .array(
      z.object({
        id: str,
        new_record: chat,
        old_quote: quoted.nullable(),
        evidence_key: str,
        old_decision_summaries: oldDecisionSummary.array().optional().default([]),
      }),
    )
    .default([]),
  evidence_keys: z.record(str, str),
  history: z.object({
    has_history: z.boolean(),
    seen_count: count,
    quotes: z.record(str, quoted),
    actions: action.array().optional().default([]),
    deferred_corrections: deferredCorrection.array().optional().default([]),
    deferred: decision.array().optional().default([]),
    regroup_records: regroupRecord.array().optional(),
  }),
  regroup_records: regroupRecord.array().optional(),
  locked_field_groups: strings.array().optional(),
  warnings: strings,
  decisions: decision.array(),
  items: item.array(),
  risks: z.array(z.object({ ...identified, task_id: str.nullish(), next_action: str.optional() })),
  actions: action.array().optional().default([]),
  action_suggestions: actionSuggestion.array().optional().default([]),
  deferred_corrections: deferredCorrection.array().optional().default([]),
  merges: z
    .array(z.object({ reminder_id: str, merged_from: str, batch_id: str.optional() }))
    .optional()
    .default([]),
  unchanged: z.array(z.object({ ...source, task_id: str, reason: str })),
  counts: z.object({ pending: count, confirmed: count, modified: count, rejected: count, deferred: count }),
  analysis: z
    .object({
      status: z.enum(["completed", "skipped"]),
      model: str.optional(),
      prompt_version: str.optional(),
      cost: num.nullable().optional(),
      calls: count.optional(),
      retries: count.optional(),
      duration_ms: count.optional(),
    })
    .nullable(),
  ai_summary: aiSummary.optional(),
  metrics: metrics.optional(),
  can_export: z.boolean(),
  blocking_reasons: strings,
  exported: z.object({
    available: z.boolean(),
    snapshot_revision: count.nullable(),
    exported_at: str.nullable(),
  }),
});
const file = z.object({ filename: str, media_type: str, content: str });
const result = z.object({ preview });
const output = result.extend({ files: z.object({ task_table: file, change_note: file }) });
const errorBody = z.object({ error: z.object({ code: str, message: str }) });
export type Workspace = z.infer<typeof preview>;
export type Decision = z.infer<typeof decision>;
export type RegroupInput = {
  decision_ids: string[];
  groups: {
    summary?: string;
    changes: { field: string; evidence_ids: string[] }[];
    related_decision_id: string | null;
  }[];
  reason?: string;
};
export type Change = z.infer<typeof change>;
export type Task = z.infer<typeof task>;
export type Item = z.infer<typeof item>;
export type Action = z.infer<typeof action>;
export type ActionSuggestion = z.infer<typeof actionSuggestion>;
export type DeferredCorrection = z.infer<typeof deferredCorrection>;
export type AiSummary = z.infer<typeof aiSummary>;
export type Metrics = z.infer<typeof metrics>;
export type EffortRecord = z.infer<typeof effortRecord>;
export type Files = z.infer<typeof output>["files"];
export type CorrectionChoice = { record_id: string; action: "adopt" | "defer"; reason?: string };
export type Operation = {
  action: "modify" | "defer" | "reject" | "undo" | "confirm";
  reason?: string;
  changes?: Record<string, string>;
  confirm_acceptance?: boolean;
  summary?: string;
};
export type EffortInput = {
  quality_passed: boolean;
  quality_note?: string;
  manual_minutes: Record<string, number>;
  tool_minutes: Record<string, number>;
  notes?: string;
};
export class ApiError extends Error {
  constructor(
    message: string,
    readonly code = "NETWORK",
    readonly status = 0,
  ) {
    super(message);
  }
}

// The identifier only binds a page to a particular login. Authentication is HttpOnly.
let visit: string | undefined;
export function bindVisit(value?: string) {
  visit = value;
}

export async function request<T>(
  path: string,
  schema: z.ZodType<T>,
  data?: object,
  signal?: AbortSignal,
): Promise<T> {
  const multipart = data instanceof FormData;
  const started = visit;
  const guarded = !["auth/session", "auth/setup", "auth/login"].includes(path);
  // A stalled session check must settle before the next five-second heartbeat.
  const timer = AbortSignal.timeout(path === "auth/session" ? 4000 : path === "analyze" ? 210000 : 35000);
  let response: Response;
  try {
    response = await fetch("/api/" + path, {
      method: data ? "POST" : "GET",
      cache: "no-store",
      headers: {
        ...(data && !multipart ? { "content-type": "application/json" } : {}),
        ...(started && guarded ? { "x-youju-visit": started } : {}),
      },
      body: multipart ? data : JSON.stringify(data),
      signal: signal ? AbortSignal.any([timer, signal]) : timer,
    });
  } catch {
    if (signal?.aborted)
      throw new ApiError("已停止等待，分析可能仍在进行。请先刷新结果，避免重复分析。", "ABORT");
    throw new ApiError(
      timer.aborted ? "等待超时，请刷新结果查看是否已保存。" : "连接中断，请检查本机服务后重试。",
    );
  }
  const json: unknown = await response.json().catch(() => null);
  if (guarded && started !== visit) throw new ApiError("账号已切换。", "SESSION_CHANGED", 401);
  if (!response.ok) {
    const parsed = errorBody.safeParse(json);
    if (
      guarded &&
      (response.status === 401 || (parsed.success && parsed.data.error.code === "CHANGE_REQUIRED"))
    ) {
      window.dispatchEvent(new Event("youju:expired"));
    }
    throw parsed.success
      ? new ApiError(parsed.data.error.message, parsed.data.error.code, response.status)
      : new ApiError("请求失败，请检查本机服务后重试。", "SERVER", response.status);
  }
  const parsed = schema.safeParse(json);
  if (!parsed.success) throw new ApiError("返回内容格式异常，已停止更新页面。请刷新后重试。", "FORMAT");
  return parsed.data;
}

const version = (w: Workspace) => ({ workspace_id: w.workspace_id, revision: w.revision });
export const MAX_UPLOAD_BYTES = 5 * 1024 * 1024;

export function validateFile(file: File) {
  if (!/\.csv$/i.test(file.name) || /[/\\\x00-\x1f]/.test(file.name))
    throw new ApiError("请选择文件名有效的 UTF-8 CSV 文件。", "FILE");
  if (file.size === 0) throw new ApiError("文件是空的，请换一份有内容的 CSV。", "FILE");
  if (file.size > MAX_UPLOAD_BYTES) throw new ApiError("单个文件最大为 5 MB，请缩小后重试。", "FILE");
}

export async function uploadKind(file: File) {
  validateFile(file);
  const header = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(/[\r\n]/, 1)[0]);
    reader.onerror = () => reject(new ApiError("文件读取失败，请重新选择。", "FILE"));
    reader.readAsText(file.slice(0, 2048));
  });
  const columns = header
    .split(",")
    .map((col) =>
      col
        .trim()
        .replace(/^"(.*)"$/, "$1")
        .trim(),
    )
    .join(",");
  if (columns === "编号,时间,来源,内容") return "chat";
  if (/^编号,工作项,责任人,当前安排,截止日,验收条件(,核对记录)?$/.test(columns)) return "table";
  return "unknown";
}

/** Only route the two files by their headers. Full parsing stays on the server. */
export async function sortUploads(files: File[]): Promise<[File, File]> {
  if (files.length !== 2) throw new ApiError("请一次选择一份任务表和一份聊天记录。", "FILE");
  files.forEach(validateFile);
  const [a, b] = await Promise.all(files.map(uploadKind));
  if (a === "table" && b === "chat") return [files[0], files[1]];
  if (a === "chat" && b === "table") return [files[1], files[0]];
  throw new ApiError("没有识别出一份任务表和一份聊天记录。请检查两份 CSV 的表头，或分别选择文件。", "FILE");
}
export const api = {
  get: (id: string) => request("workspaces/" + encodeURIComponent(id), preview),
  importFiles: (table: File | string, chat?: File, revision?: number) => {
    const body = new FormData();
    if (typeof table === "string") {
      body.set("workspace_id", table);
      if (revision !== undefined) body.set("revision", String(revision));
    } else {
      validateFile(table);
      body.set("task_table", table);
    }
    if (chat) {
      validateFile(chat);
      body.set("chat", chat);
    }
    return request("import", preview, body);
  },
  analyze: (
    w: Workspace,
    choices: string[] | CorrectionChoice[],
    signal: AbortSignal,
    question?: string,
    confirmCompany = false,
  ) => {
    const legacy = choices.every((c) => typeof c === "string");
    const correction_decisions: CorrectionChoice[] = legacy
      ? []
      : (choices as CorrectionChoice[]).map((c) => ({
          record_id: c.record_id,
          action: c.action,
          reason: c.reason?.trim() || undefined,
        }));
    // Older callers only send IDs. Structured choices already contain adoptions.
    const confirmed = legacy ? (choices as string[]) : [];
    return request(
      "analyze",
      result,
      {
        ...version(w),
        question: question || undefined,
        confirm_company_data: confirmCompany || undefined,
        confirm_corrections: confirmed,
        correction_decisions,
      },
      signal,
    );
  },
  decide: (w: Workspace, id: string, operation: Operation) =>
    request(
      "decisions",
      result.extend({
        merged_into: str.optional(),
        merged_from: str.optional(),
        merge_id: str.optional(),
      }),
      { ...version(w), decision_id: id, ...operation },
    ),
  regroup: (w: Workspace, input: RegroupInput) =>
    request(
      "decisions/regroup",
      result.extend({
        replaced_decision_ids: strings.min(1),
        decision_ids: strings.min(1),
      }),
      { ...input, ...version(w) },
    ),
  relationship: (w: Workspace, id: string, target: string | null, reason?: string) =>
    request("decisions/relationship", result, {
      ...version(w),
      decision_id: id,
      related_decision_id: target,
      reason: reason?.trim() || undefined,
    }),
  split: (w: Workspace, id: string, groups: string[][], reason?: string, summaries?: string[]) =>
    request("decisions/" + encodeURIComponent(id) + "/split", result, {
      ...version(w),
      groups,
      reason: reason?.trim() || undefined,
      summaries,
    }),
  unlink: (w: Workspace, id: string, reason?: string) =>
    request("decisions/" + encodeURIComponent(id) + "/unlink-reminder", result, {
      ...version(w),
      reason: reason?.trim() || undefined,
    }),
  undoMerge: (w: Workspace, reminderId: string) =>
    request("reminders/" + encodeURIComponent(reminderId) + "/undo-merge", result, version(w)),
  close: (w: Workspace, id: string, resolution: string, ids: string[]) =>
    request("items/" + encodeURIComponent(id) + "/close", result, {
      ...version(w),
      resolution,
      evidence_ids: ids,
    }),
  closeAction: (w: Workspace, id: string, resolution: string, ids: string[]) =>
    request("actions/" + encodeURIComponent(id) + "/close", result, {
      ...version(w),
      resolution,
      evidence_ids: ids,
    }),
  dismissSuggestion: (w: Workspace, actionId: string) =>
    request("actions/" + encodeURIComponent(actionId) + "/dismiss-suggestion", result, version(w)),
  saveEffort: (w: Workspace, effort: EffortInput) =>
    request("metrics/effort", result.extend({ effort: effortRecord }), {
      ...version(w),
      ...effort,
    }),
  export: (w: Workspace) => request("export", output, version(w)),
  next: (w: Workspace) => request("continue", preview, version(w)),
};

export async function example(type: "tasks" | "chat") {
  const res = await fetch("/examples/" + type + ".csv");
  if (!res.ok) throw new ApiError("示例文件暂时无法载入，请重试。", "EXAMPLE");
  return new File([await res.blob()], type === "tasks" ? "当前工作清单.csv" : "本批聊天.csv", {
    type: "text/csv",
  });
}

export function download(file: Files["task_table"]) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([file.content], { type: file.media_type }));
  link.download = file.filename.replace(/^青禾/, "有据").replace(/[/\\]/g, "_");
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 60000);
}
