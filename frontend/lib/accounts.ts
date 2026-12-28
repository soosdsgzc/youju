import { z } from "zod";
import { request } from "./api";

const text = z.string();
const flag = z.boolean();
const id = text.regex(/^[a-f0-9]{32}$/);
const source = text.regex(/^[a-f0-9]{16}$/);
const person = { id, name: text, username: text, must_change: flag };
const auth = z.object({
  setup_required: flag,
  user: z
    .object({
      ...person,
      role: z.enum(["admin", "member"]),
      can_analyze: flag,
      visit: text.regex(/^[a-f0-9]{24}$/),
    })
    .nullable(),
});
const count = z.number().int().nonnegative();
const audience = z.object({
  members: z
    .object({
      id,
      version: count.positive(),
      name: text,
      username: text,
      enabled: flag,
      via: z.enum(["source", "batch", "none"]),
    })
    .array(),
  updated: count,
});
export type Viewer = z.infer<typeof audience>["members"][number];
export type BatchGrant = Pick<Viewer, "id" | "version"> & { allow: boolean };
const member = z.object({
  ...person,
  enabled: flag,
  temporary_expired: flag,
  last_login: count.nullable(),
  version: count.positive(),
  access: z.object({ sources: source.array(), batches: id.array(), can_analyze: flag }),
});
const directory = z.object({
  members: member.array(),
  sources: z.object({ source_id: source, name: text, enabled: flag }).array(),
  batches: z
    .object({
      receipt_id: id,
      source_id: source,
      project: text,
      batch_id: text,
      received_at: text,
      task_count: count,
      message_count: count,
      sample: flag,
    })
    .array(),
});

export type AuthState = z.infer<typeof auth>;
export type User = NonNullable<AuthState["user"]>;
export type Member = z.infer<typeof member>;
export type Directory = z.infer<typeof directory>;
export type Access = Member["access"];
export const usernamePattern = "[a-zA-Z0-9][a-zA-Z0-9_.\\-]{2,39}";
export const passwordHint = "12 至 128 个字符，至少包含 4 个不同字符";
export const nameHint = "3 至 40 位，以字母或数字开头，可包含点、下划线和短横线";
const target = (m: Member) => ({ id: m.id, version: m.version });
export const accounts = {
  session: (signal?: AbortSignal) => request("auth/session", auth, undefined, signal),
  login: (username: string, password: string) => request("auth/login", auth, { username, password }),
  setup: (name: string, username: string, password: string) =>
    request("auth/setup", auth, { name, username, password }),
  change: (current_password: string, password: string) =>
    request("auth/change", auth, { current_password, password }),
  logout: () => request("auth/logout", auth, {}),
  directory: (signal?: AbortSignal) => request("admin/list", directory, {}, signal),
  batchAccess: (receipt_id: string, changes: BatchGrant[] = [], signal?: AbortSignal) =>
    request("admin/batch-access", audience, { receipt_id, changes }, signal),
  create: (name: string, username: string, password: string, access: Access) =>
    request("admin/create", member, { name, username, password, access }),
  update: (m: Member, access: Access) => request("admin/update", member, { ...target(m), access }),
  switch: (m: Member) => request("admin/switch", member, { ...target(m), enabled: !m.enabled }),
  reset: (m: Member, password: string) => request("admin/reset", member, { ...target(m), password }),
};
