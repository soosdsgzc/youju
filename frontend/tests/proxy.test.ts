// @vitest-environment node
import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { GET, POST } from "../app/api/[...segments]/route";

const origin = "http://127.0.0.1:3000";
const backend = "http://127.0.0.1:8000";
const body = JSON.stringify({ workspace_id: "ws_abcdef", revision: 3 });

function send(path: string, source = origin) {
  return POST(
    new NextRequest(origin + path, {
      method: "POST",
      headers: {
        host: "127.0.0.1:3000",
        origin: source,
        "content-type": "application/json",
        "content-length": String(Buffer.byteLength(body)),
      },
      body,
    }),
  );
}

describe("本机同源接口", () => {
  const upstream = vi.fn<typeof fetch>();
  beforeEach(() => {
    vi.stubEnv("BACKEND_URL", backend);
    vi.stubGlobal("fetch", upstream);
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
    upstream.mockReset();
  });

  it.each([
    "/api/auth/setup",
    "/api/auth/login",
    "/api/auth/logout",
    "/api/auth/change",
    "/api/admin/list",
    "/api/admin/create",
    "/api/admin/update",
    "/api/admin/switch",
    "/api/admin/reset",
    "/api/connections/create",
    "/api/connections/list",
    "/api/connections/switch",
    "/api/connections/open",
    "/api/connections/sample",
    "/api/conversations/example",
    "/api/conversations/question",
    "/api/decisions/regroup",
    "/api/decisions/relationship",
    "/api/decisions/K12/split",
    "/api/decisions/K12/unlink-reminder",
    "/api/reminders/K3/undo-merge",
    "/api/actions/F6/close",
    "/api/actions/F6/dismiss-suggestion",
    "/api/metrics/effort",
    "/api/decisions",
    "/api/items/G3/close",
  ])("仅向本机后端提交一次 %s", async (path) => {
    upstream.mockResolvedValueOnce(Response.json({ preview: { revision: 4 } }));
    const result = await send(path);
    expect(result.status).toBe(200);
    expect(await result.json()).toEqual({ preview: { revision: 4 } });
    expect(upstream).toHaveBeenCalledTimes(1);
    const [url, init] = upstream.mock.calls[0];
    expect(url).toBe(backend + path);
    expect(init?.method).toBe("POST");
    expect(new Headers(init?.headers).get("x-youju-console")).toBe(
      path.startsWith("/api/connections/") ? "local" : null,
    );
    expect(new TextDecoder().decode(init?.body as ArrayBuffer)).toBe(body);
  });

  it("接入包只接受本机后端返回的 ZIP，不把浏览器凭据传给后端", async () => {
    const path = "/api/connections/kit";
    const get = () =>
      GET(
        new NextRequest(origin + path, {
          headers: { host: "127.0.0.1:3000", authorization: "untrusted", cookie: "untrusted" },
        }),
      );
    upstream.mockResolvedValueOnce(new Response("zip", { headers: { "content-type": "application/zip" } }));
    const result = await get();
    expect(result.status).toBe(200);
    expect(result.headers.get("content-disposition")).toContain("youju-connect-v1.zip");
    expect(result.headers.get("cache-control")).toBe("no-store");
    expect(upstream.mock.calls[0][1]?.headers).toEqual({ "x-youju-console": "local" });
    upstream.mockResolvedValueOnce(new Response("bad", { headers: { "content-type": "text/html" } }));
    expect((await get()).status).toBe(502);
  });

  it("仅读取本产品会话，保留页面标识，拒绝其他凭据和非登录响应设置 Cookie", async () => {
    const value = crypto.randomUUID().replaceAll("-", "") + crypto.randomUUID().slice(0, 8) + "ABC";
    const visit = "a".repeat(24);
    const opaque = "youju_session=" + value;
    const cookie = opaque + "; Max-Age=28800; HttpOnly; Path=/api; SameSite=Strict";
    upstream.mockResolvedValueOnce(Response.json({ user: null }, { headers: { "set-cookie": cookie } }));
    const result = await GET(
      new NextRequest(origin + "/api/conversations", {
        headers: {
          host: "127.0.0.1:3000",
          cookie: "other=value; " + opaque,
          authorization: "ignored",
          "x-youju-visit": visit,
        },
      }),
    );
    const forwarded = new Headers(upstream.mock.calls[0][1]?.headers);
    expect(forwarded.get("cookie")).toBe(opaque);
    expect(forwarded.get("x-youju-visit")).toBe(visit);
    expect(forwarded.has("authorization")).toBe(false);
    expect(result.headers.has("set-cookie")).toBe(false);
    upstream.mockResolvedValueOnce(Response.json({ user: {} }, { headers: { "set-cookie": cookie } }));
    expect((await send("/api/auth/login")).headers.get("set-cookie")).toBe(cookie);
    upstream.mockResolvedValueOnce(Response.json({ user: {} }, { headers: { "set-cookie": "other=x" } }));
    expect((await send("/api/auth/login")).headers.has("set-cookie")).toBe(false);
  });

  it("保留后端的版本冲突，交由页面提示刷新", async () => {
    const conflict = { error: { code: "REVISION_CONFLICT", message: "请刷新" } };
    upstream.mockResolvedValueOnce(Response.json(conflict, { status: 409 }));
    const result = await send("/api/decisions/K1/split");
    expect(result.status).toBe(409);
    expect(await result.json()).toEqual(conflict);
    expect(upstream).toHaveBeenCalledTimes(1);
  });

  it.each([
    "/api/admin/grant",
    "/api/admin/list/more",
    "/api/auth/session",
    "/api/auth/register",
    "/api/connect/v1/batches",
    "/api/connections/kit",
    "/api/connections/secret",
    "/api/decisions/K1/regroup",
    "/api/decisions/relationship/extra",
    "/api/actions/F1/split",
    "/api/decisions/K1/close",
    "/api/decisions/K1/split/extra",
    "/api/metrics/other",
    "/api/conversations",
    "/api/conversations/ws_a123456789ab/2",
    "/api/conversations/question/extra",
    "/api/items/F1/dismiss-suggestion",
    "/api/reminders/K1/unlink-reminder",
  ])("未声明的操作 %s 不转发", async (path) => {
    expect((await send(path)).status).toBe(404);
    expect(upstream).not.toHaveBeenCalled();
  });

  it.each(["/api/auth/session", "/api/conversations", "/api/conversations/ws_a123456789ab/3"])(
    "只读对话不缓存 %s",
    async (path) => {
      upstream.mockResolvedValueOnce(Response.json({ entries: [] }));
      const result = await GET(new NextRequest(origin + path, { headers: { host: "127.0.0.1:3000" } }));
      expect(result.status).toBe(200);
      expect(result.headers.get("cache-control")).toBe("no-store");
      expect(upstream.mock.calls[0][0]).toBe(backend + path);
    },
  );
  it.each([
    "/api/conversations/ws_bad/1",
    "/api/conversations/ws_12345678/0",
    "/api/conversations/ws_12345678/1/raw",
  ])("对话路径不匹配时拒绝读取 %s", async (path) => {
    expect((await GET(new NextRequest(origin + path))).status).toBe(404);
    expect(upstream).not.toHaveBeenCalled();
  });
  it.each([
    "/api/connections/create",
    "/api/auth/setup",
    "/api/auth/login",
    "/api/admin/create",
    "/api/admin/update",
    "/api/admin/switch",
    "/api/connections/switch",
    "/api/connections/open",
    "/api/conversations/question",
    "/api/conversations/example",
    "/api/decisions/K12/split",
    "/api/decisions/regroup",
    "/api/decisions/relationship",
  ])("拒绝其他来源或读取请求调用写接口 %s", async (path) => {
    expect((await send(path, "http://localhost:3001")).status).toBe(403);
    expect((await GET(new NextRequest(origin + path))).status).toBe(404);
    expect(upstream).not.toHaveBeenCalled();
  });
});
