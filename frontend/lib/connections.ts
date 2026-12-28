import { z } from "zod";
import { preview, request, type Workspace } from "./api";

const id = z.string().regex(/^[a-f0-9]{16}$/);
const receipt = z.string().regex(/^[a-f0-9]{32}$/);
const count = z.number().int().nonnegative();
const source = z.object({
  source_id: id,
  name: z.string(),
  scope: z.enum(["both", "tasks", "messages"]),
  enabled: z.boolean(),
  version: count.positive(),
  received: count,
  last_received: z.string().nullable(),
});
const amounts = { receipt_id: receipt, task_count: count, message_count: count, sample: z.boolean() };
const inbox = z.object({
  sources: source.array(),
  batches: z
    .object({
      ...amounts,
      name: z.string(),
      source_id: id,
      project: z.string(),
      batch_id: z.string(),
      received_at: z.string(),
      workspace_id: z
        .string()
        .regex(/^ws_[0-9a-f]+$/)
        .nullable(),
    })
    .array(),
  before: count.nullable(),
  pending: count,
  endpoint: z
    .string()
    .regex(/^http:\/\/127\.0\.0\.1:\d{1,5}\/api\/connect\/v1\/batches$/)
    .or(z.literal("")),
});

export type Inbox = z.infer<typeof inbox>;
export type Delivery = Inbox["batches"][number];
export type Source = z.infer<typeof source>;
export type InboxStatus = "all" | "pending" | "used";
export const connections = {
  model: (signal: AbortSignal) =>
    request(
      "health",
      z.object({
        model: z.string(),
        model_target: z.string(),
        api_key_configured: z.boolean(),
      }),
      undefined,
      signal,
    ),
  list: (query = "", before?: number, signal?: AbortSignal, status: InboxStatus = "all") =>
    request("connections/list", inbox, { query, before, status }, signal),
  pending: (signal: AbortSignal) =>
    request("connections/list", z.object({ pending: count }), { count_only: true }, signal),
  create: (name: string, scope: Source["scope"]) =>
    request("connections/create", z.object({ source_id: id }), { name, scope }),
  change: (s: Source) =>
    request("connections/switch", z.object({ source_id: id }), {
      source_id: s.source_id,
      version: s.version,
      enabled: !s.enabled,
    }),
  sample: (source_id: string) =>
    request("connections/sample", z.object({ ...amounts, duplicate: z.boolean() }), { source_id }),
  open: (item: Delivery, w: Workspace | null) =>
    request("connections/open", preview, {
      receipt_id: item.receipt_id,
      ...(!item.workspace_id && !item.task_count && w
        ? { workspace_id: w.workspace_id, revision: w.revision }
        : {}),
    }),
};
