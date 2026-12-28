import type { NextRequest } from "next/server";

export const runtime = "nodejs";
const failure = (code: string, message: string, status: number) =>
  Response.json({ error: { code, message } }, { status });

const readRoute =
  /^\/api\/(health|conversations(?:\/ws_[a-f\d]{8,32}\/[1-9]\d{0,8})?|workspaces\/ws_[a-f\d]+)$/;
const writeRoutes = [
  /^\/api\/auth\/(setup|login|logout|change)$/,
  /^\/api\/admin\/(list|create|update|switch|reset|batch-access)$/,
  /^\/api\/connections\/(list|create|switch|sample|open)$/,
  /^\/api\/conversations\/(question|example)$/,
  /^\/api\/(import|analyze|decisions|continue|export|metrics\/effort)$/,
  /^\/api\/decisions\/(regroup|relationship)$/,
  /^\/api\/decisions\/[A-Za-z\d_.-]+\/(split|unlink-reminder)$/,
  /^\/api\/reminders\/[A-Za-z\d_.-]+\/undo-merge$/,
  /^\/api\/items\/[A-Za-z\d_.-]+\/close$/,
  /^\/api\/actions\/[A-Za-z\d_.-]+\/(close|dismiss-suggestion)$/,
];

async function forward(request: NextRequest) {
  const path = request.nextUrl.pathname;
  const write = request.method === "POST";
  const kit = !write && path === "/api/connections/kit";
  const valid = write
    ? writeRoutes.some((route) => route.test(path))
    : kit || path === "/api/auth/session" || readRoute.test(path);
  if (!valid) return failure("NOT_FOUND", "这个操作不可用。", 404);
  const host = request.headers.get("host");
  const origin = request.headers.get("origin");
  if (
    !host ||
    !/^(127\.0\.0\.1|localhost)(:\d+)?$/.test(host) ||
    ((write || origin) && origin !== "http://" + host)
  ) {
    return failure("FORBIDDEN", "请在本机核对台内操作。", 403);
  }
  const target = process.env.BACKEND_URL || "http://127.0.0.1:8000";
  if (!/^http:\/\/127\.0\.0\.1:\d{1,5}$/.test(target)) {
    return failure("BAD_TARGET", "请检查本机后端地址。", 503);
  }
  const contentType = request.headers.get("content-type") || "";
  const upload = path === "/api/import";
  if (write && !(upload ? /^multipart\/form-data;/ : /^application\/json\b/).test(contentType))
    return failure("FORMAT", "请求格式不正确，请重新提交。", 415);
  const auth = path.startsWith("/api/auth/");
  const limit = auth ? 4096 : (upload ? 11 : 2) * 1024 * 1024;
  if (
    write &&
    (!request.headers.has("content-length") || Number(request.headers.get("content-length")) > limit)
  )
    return failure("TOO_LARGE", "提交内容过大或长度未知，请检查文件。", 413);
  const timer = AbortSignal.timeout(path === "/api/analyze" ? 205000 : 30000);
  // Never relay unrelated cookies, bearer credentials or client-supplied operator flags.
  const session = request.cookies.get("youju_session")?.value;
  const visit = request.headers.get("x-youju-visit");
  const headers: Record<string, string> = {};
  if (write) headers["content-type"] = contentType;
  if (path.startsWith("/api/connections/")) headers["x-youju-console"] = "local";
  if (session && /^[a-zA-Z0-9_-]{43}$/.test(session)) headers.cookie = "youju_session=" + session;
  if (visit && /^[a-f0-9]{24}$/.test(visit)) headers["x-youju-visit"] = visit;
  try {
    const result = await fetch(target + path, {
      method: request.method,
      body: write ? await request.arrayBuffer() : undefined,
      headers,
      redirect: "error",
      cache: "no-store",
      signal: timer,
    });
    if (kit && result.ok && result.headers.get("content-type") === "application/zip") {
      return new Response(result.body, {
        headers: {
          "Content-Type": "application/zip",
          "Content-Disposition": 'attachment; filename="youju-connect-v1.zip"',
          "Cache-Control": "no-store",
          "X-Content-Type-Options": "nosniff",
        },
      });
    }
    if (!result.headers.get("content-type")?.includes("application/json"))
      return failure("INVALID_RESPONSE", "后端返回了无法读取的内容。请重新载入。", 502);
    const responseHeaders = new Headers({
      "Content-Type": "application/json",
      "Cache-Control": "no-store",
    });
    if (write && auth && result.ok) {
      const cookie = result.headers.get("set-cookie");
      // Only the account cookie may be set. Drop upstream attributes outside this contract.
      const pair = cookie?.split(";", 1)[0];
      if (path === "/api/auth/logout")
        responseHeaders.set(
          "set-cookie",
          "youju_session=; Max-Age=0; HttpOnly; Path=/api; SameSite=Strict",
        );
      else if (pair && /^youju_session=[a-zA-Z0-9_-]{43}$/.test(pair))
        responseHeaders.set("set-cookie", pair + "; Max-Age=28800; HttpOnly; Path=/api; SameSite=Strict");
    }
    return new Response(result.body, { status: result.status, headers: responseHeaders });
  } catch {
    return timer.aborted
      ? failure("TIMEOUT", "本次等待超时，服务端可能仍在处理。请先刷新结果。", 504)
      : failure("OFFLINE", "连接不到本机后端，请检查服务后重试。", 503);
  }
}

export { forward as GET, forward as POST };
