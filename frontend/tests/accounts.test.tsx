import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import Home from "../app/page";
import {
  accounts,
  type Viewer,
  type User,
  type Directory,
  type Member,
  type AuthState,
} from "../lib/accounts";
import { connections, type Inbox } from "../lib/connections";
import { api, ApiError, type Workspace } from "../lib/api";
import { conversations } from "../lib/conversation";
import { sample } from "./sample";

const owner: User = {
  name: "王蕾",
  id: "a".repeat(32),
  username: "wanglei",
  must_change: false,
  role: "admin",
  can_analyze: true,
  visit: "1".repeat(24),
};
const member: User = {
  name: "王宁",
  id: "b".repeat(32),
  username: "wangning",
  must_change: false,
  role: "member",
  can_analyze: false,
  visit: "2".repeat(24),
};
const session = (user: User | null): AuthState => ({ setup_required: false, user });
const sid = "a".repeat(16);
const bid = "d".repeat(32);
const row: Member = {
  id: member.id,
  name: member.name,
  username: member.username,
  must_change: false,
  enabled: true,
  temporary_expired: false,
  access: { sources: [], batches: [bid], can_analyze: false },
  version: 2,
  last_login: null,
};
const batch = {
  receipt_id: bid,
  source_id: sid,
  batch_id: "qa-01",
  project: "获准的演练",
  task_count: 1,
  message_count: 2,
  received_at: "2026-12-27T08:00:00+08:00",
  sample: true,
};
const directory: Directory = {
  members: [row],
  batches: [batch],
  sources: [{ name: "交付组", source_id: sid, enabled: true }],
};
const inbox: Inbox = {
  endpoint: "",
  sources: [],
  pending: 1,
  before: null,
  batches: [{ ...batch, name: "交付组", workspace_id: null }],
};
const click = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));
function go(to: string) {
  act(() => {
    history.pushState(null, "", "#" + to);
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });
}
function type(field: string, value: string) {
  fireEvent.change(document.querySelector('input[name="' + field + '"]')!, { target: { value } });
}

beforeEach(() => {
  history.replaceState(null, "", "/");
  localStorage.removeItem("youju:" + member.id + ":last");
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
  vi.spyOn(accounts, "session").mockResolvedValue(session(owner));
  vi.spyOn(accounts, "directory").mockResolvedValue(directory);
  vi.spyOn(conversations, "list").mockResolvedValue({ entries: [], unreadable: 0 });
  vi.spyOn(connections, "list").mockResolvedValue(inbox);
  vi.spyOn(connections, "pending").mockResolvedValue({ pending: 1 });
  vi.spyOn(conversations, "read").mockResolvedValue({
    batch_id: sample().batch_id,
    question: "",
    steps: [],
    turns: [],
  });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("首位管理员需要两次密码一致，未完成登录不请求工作区或成员表", async () => {
  history.replaceState(null, "", "/?workspace=ws_12345678");
  vi.mocked(accounts.session).mockResolvedValue({ setup_required: true, user: null });
  const setup = vi.spyOn(accounts, "setup");
  const get = vi.spyOn(api, "get");
  render(<Home />);
  await screen.findByText("创建首位管理员");
  type("displayName", "管理员");
  type("username", "owner");
  type("password", crypto.randomUUID());
  type("repeat", crypto.randomUUID());
  click("创建并进入");
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(get).not.toHaveBeenCalled();
  expect(setup).not.toHaveBeenCalled();
  expect(accounts.directory).not.toHaveBeenCalled();
});

it("成员临时登录必须更改密码才看得到工作台", async () => {
  vi.mocked(accounts.session).mockResolvedValue(session({ ...member, must_change: true }));
  const change = vi.spyOn(accounts, "change").mockResolvedValue(session(member));
  render(<Home />);
  await screen.findByText("设置个人密码");
  expect(screen.queryByRole("banner")).toBeNull();
  const value = crypto.randomUUID();
  type("current", crypto.randomUUID());
  type("password", value);
  type("repeat", value);
  click("保存新密码");
  await screen.findByRole("banner");
  expect(change).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole("link", { name: "管理台" })).toBeNull();
});

it("管理台只在二次确认后停用账号，更新后可再次启用", async () => {
  history.replaceState(null, "", "/#admin");
  const update = vi.spyOn(accounts, "switch").mockResolvedValue({ ...row, version: 3, enabled: false });
  render(<Home />);
  await screen.findByRole("button", { name: "停用" });
  click("停用");
  expect(update).not.toHaveBeenCalled();
  click("取消");
  expect(update).not.toHaveBeenCalled();
  click("停用");
  click("确认停用");
  await screen.findByRole("button", { name: "启用" });
  expect(update).toHaveBeenCalledWith(row);
});

it("整来源授权包含以后收到的资料，撤销来源时不能残留隐式单批授权", async () => {
  history.replaceState(null, "", "/#admin");
  const update = vi
    .spyOn(accounts, "update")
    .mockResolvedValue({ ...row, version: 3, access: { sources: [], batches: [], can_analyze: true } });
  render(<Home />);
  await screen.findByRole("button", { name: "编辑权限" });
  click("编辑权限");
  click("整个来源");
  expect(screen.getByText(/现在和以后/)).toBeTruthy();
  const source = screen.getByRole("checkbox", { name: "交付组" });
  fireEvent.click(source);
  click("指定批次");
  expect((screen.getByRole("checkbox", { name: /获准的演练/ }) as HTMLInputElement).disabled).toBe(true);
  click("整个来源");
  fireEvent.click(screen.getByRole("checkbox", { name: "交付组" }));
  fireEvent.click(screen.getByRole("checkbox", { name: /允许调用 AI 分析/ }));
  click("保存权限");
  await waitFor(() =>
    expect(update).toHaveBeenCalledWith(row, { sources: [], batches: [], can_analyze: true }),
  );
});

it("成员打开管理台链接不会请求管理接口，选择授权资料后落在工作台，可直接看原文", async () => {
  vi.mocked(accounts.session).mockResolvedValue(session(member));
  const w: Workspace = {
    ...sample(),
    analysis: null,
    new_record_count: 2,
    changed_records: [],
    decisions: [],
  };
  vi.spyOn(connections, "open").mockResolvedValue(w);
  vi.spyOn(api, "analyze");
  history.replaceState(null, "", "/#admin");
  render(<Home />);
  await screen.findByText("获准的演练");
  expect(accounts.directory).not.toHaveBeenCalled();
  expect(screen.queryByText("接入管理")).toBeNull();
  expect(screen.queryByText("添加来源")).toBeNull();
  expect(screen.queryByRole("button", { name: /管理查看权限/ })).toBeNull();
  click(/获准的演练/);
  expect(screen.queryByRole("button", { name: /管理查看权限/ })).toBeNull();
  click("添加到对话");
  await screen.findByRole("button", { name: "查看原文" });
  expect(location.hash).toBe("#workbench");
  expect(new URLSearchParams(location.search).get("workspace")).toBe(w.workspace_id);
  expect(screen.queryByText(/按用量计费/)).toBeNull();
  click("查看原文");
  expect(screen.getByRole("dialog", { name: "本批资料" })).toBeTruthy();
  expect(api.analyze).not.toHaveBeenCalled();
});

it("关闭加号里的导入窗口后可从主导航重新打开，草稿保留", async () => {
  render(<Home />);
  const draft = await screen.findByRole("textbox", { name: "交代核对任务" });
  fireEvent.change(draft, { target: { value: "核对交付时间" } });
  click("添加资料");
  click(/企业资料\s*选用/);
  expect(await screen.findByRole("dialog", { name: "企业资料" })).toBeTruthy();
  click("关闭");
  const link = screen.getByRole("link", { name: "企业资料" });
  expect(link.getAttribute("href")).toBe("#inbox");
  vi.mocked(connections.list).mockResolvedValue({
    ...inbox,
    sources: [{ ...directory.sources[0], scope: "both", received: 1, last_received: null, version: 1 }],
  });
  go("inbox");
  await screen.findByText("获准的演练");
  go("workbench");
  expect((screen.getByRole("textbox", { name: "交代核对任务" }) as HTMLTextAreaElement).value).toBe(
    "核对交付时间",
  );
});

it("失效后关闭已打开的资料，移除工作区地址与账号信息", async () => {
  vi.mocked(accounts.session).mockResolvedValue(session(member));
  history.replaceState(null, "", "/#inbox");
  render(<Home />);
  await screen.findByText("获准的演练");
  click(/获准的演练/);
  vi.mocked(accounts.session).mockResolvedValue(session(null));
  act(() => window.dispatchEvent(new Event("youju:expired")));
  await screen.findByText("登录有据");
  expect(location.search + location.hash).toBe("");
  expect(screen.queryByText("获准的演练")).toBeNull();
  expect(screen.queryByRole("banner")).toBeNull();
});

it("撤权后不显示旧对话的快捷恢复，成员也不会看到未授权来源", async () => {
  vi.mocked(accounts.session).mockResolvedValue(session(member));
  vi.spyOn(conversations, "list").mockResolvedValue({ entries: [], unreadable: 0 });
  localStorage.setItem("youju:" + member.id + ":last", "ws_99999999");
  vi.mocked(connections.list).mockResolvedValue({ ...inbox, batches: [], pending: 0 });
  render(<Home />);
  await screen.findByRole("banner");
  await waitFor(() => expect(conversations.list).toHaveBeenCalled());
  expect(screen.queryByRole("button", { name: "继续上次对话" })).toBeNull();
  go("inbox");
  const panel = within(await screen.findByRole("main"));
  expect(await panel.findByText("暂无可查看的资料")).toBeTruthy();
  expect(panel.queryByText("接入管理")).toBeNull();
});

it("暂时断线隐藏工作台，验证同一登录后原地恢复草稿", async () => {
  render(<Home />);
  const draft = await screen.findByRole("textbox", { name: "交代核对任务" });
  fireEvent.change(draft, { target: { value: "今晚核对交付版本" } });
  vi.mocked(accounts.session).mockRejectedValueOnce(new Error("offline"));
  act(() => window.dispatchEvent(new Event("focus")));
  const cover = await screen.findByRole("dialog", { name: "暂时连不上本机服务" });
  expect(screen.queryByRole("textbox", { name: "交代核对任务" })).toBeNull();
  expect(fireEvent(cover, new Event("cancel", { cancelable: true }))).toBe(false);
  click("重新连接");
  expect(await screen.findByRole("textbox", { name: "交代核对任务" })).toBe(draft);
  expect((draft as HTMLTextAreaElement).value).toBe("今晚核对交付版本");
});

it("断线期间换成另一个账号，重新验证后丢弃之前的草稿", async () => {
  render(<Home />);
  const draft = await screen.findByRole("textbox", { name: "交代核对任务" });
  fireEvent.change(draft, { target: { value: "仅管理员可见的草稿" } });
  vi.mocked(accounts.session)
    .mockRejectedValueOnce(new Error("offline"))
    .mockResolvedValue(session(member));
  act(() => window.dispatchEvent(new Event("focus")));
  await screen.findByText("暂时连不上本机服务");
  act(() => window.dispatchEvent(new Event("online")));
  const fresh = await screen.findByRole("textbox", { name: "查找获准的资料" });
  expect(fresh).not.toBe(draft);
  expect((fresh as HTMLTextAreaElement).value).toBe("");
  expect(screen.queryByRole("link", { name: "管理台" })).toBeNull();
});

const viewers: Viewer[] = [
  { id: member.id, name: member.name, username: member.username, enabled: true, via: "none", version: 2 },
  { id: "c".repeat(32), name: "何明", username: "heming", enabled: true, via: "batch", version: 4 },
  { id: "d".repeat(32), name: "杨华", username: "yanghua", enabled: true, via: "source", version: 3 },
  { id: "e".repeat(32), name: "吴玮", username: "wuwei", enabled: false, via: "none", version: 1 },
];
const adminInbox: Inbox = {
  ...inbox,
  sources: [{ ...directory.sources[0], scope: "both", received: 1, last_received: null, version: 1 }],
};
async function audience() {
  vi.mocked(connections.list).mockResolvedValue(adminInbox);
  const grants = vi.spyOn(accounts, "batchAccess").mockResolvedValue({ members: viewers, updated: 0 });
  history.replaceState(null, "", "/#inbox");
  render(<Home />);
  fireEvent.click(await screen.findByRole("button", { name: /管理查看权限，获准的演练，qa-01/ }));
  await screen.findByText("杨华");
  return grants;
}
const tick = (name: RegExp) => screen.getByRole("checkbox", { name }) as HTMLInputElement;

it("按资料批量授权，搜索和筛选不丢改动，来源授权与停用账号有保护", async () => {
  const grants = await audience();
  expect(tick(/杨华/).disabled).toBe(true);
  expect(tick(/杨华/).checked).toBe(true);
  expect(tick(/吴玮/).disabled).toBe(true);
  fireEvent.click(tick(/王宁/));
  const search = screen.getByRole("searchbox", { name: "查找成员" });
  fireEvent.change(search, { target: { value: "heming" } });
  fireEvent.click(tick(/何明/));
  fireEvent.change(search, { target: { value: "" } });
  click("只看已选");
  expect(screen.queryByRole("checkbox", { name: /何明/ })).toBeNull();
  expect(tick(/王宁/).checked).toBe(true);
  expect(grants).toHaveBeenCalledTimes(1);
  click("保存权限");
  await screen.findByText(/已更新权限，新增 1 人 · 撤回 1 人/);
  expect(grants).toHaveBeenLastCalledWith(bid, [
    { id: member.id, version: 2, allow: true },
    { id: viewers[1].id, version: 4, allow: false },
  ]);
});

it("其他管理员已修改时禁用保存，重新读取名单后清除过期选择", async () => {
  const grants = await audience();
  grants.mockRejectedValueOnce(new ApiError("名单已变化，请刷新", "MEMBER_CHANGED", 409));
  fireEvent.click(tick(/王宁/));
  click("保存权限");
  await screen.findByText("名单已变化，请刷新");
  expect(tick(/王宁/).disabled).toBe(true);
  expect((screen.getByRole("button", { name: "保存权限" }) as HTMLButtonElement).disabled).toBe(true);
  click("重新读取");
  await screen.findByText("王宁");
  expect(tick(/王宁/).checked).toBe(false);
  expect(grants).toHaveBeenCalledTimes(3);
});

it("从服务端分页筛选选用状态，翻页时保留搜索条件", async () => {
  vi.mocked(connections.list).mockResolvedValue(adminInbox);
  history.replaceState(null, "", "/#inbox");
  render(<Home />);
  await screen.findByText("获准的演练");
  vi.mocked(connections.list).mockResolvedValue({ ...adminInbox, before: 27 });
  click("待选用");
  await waitFor(() =>
    expect(connections.list).toHaveBeenLastCalledWith("", undefined, undefined, "pending"),
  );
  await waitFor(() =>
    expect(
      (screen.getByRole("button", { name: "待选用" }) as HTMLButtonElement).getAttribute("aria-pressed"),
    ).toBe("true"),
  );
  fireEvent.change(screen.getByRole("textbox", { name: "搜索企业资料" }), { target: { value: "演练" } });
  click("搜索");
  await waitFor(() =>
    expect(connections.list).toHaveBeenLastCalledWith("演练", undefined, undefined, "pending"),
  );
  vi.mocked(connections.list).mockResolvedValue({ ...adminInbox, batches: [] });
  fireEvent.click(await screen.findByRole("button", { name: "加载更早的资料" }));
  await waitFor(() => expect(connections.list).toHaveBeenLastCalledWith("演练", 27, undefined, "pending"));
});

it("成员首页可按批次号查找资料，未授权 AI 时不会把搜索词作为问题发送", async () => {
  vi.mocked(accounts.session).mockResolvedValue(session(member));
  const analyze = vi.spyOn(api, "analyze");
  const ask = vi.spyOn(conversations, "ask");
  render(<Home />);
  const lookup = await screen.findByRole("textbox", { name: "查找获准的资料" });
  await waitFor(() =>
    expect(screen.getByRole("link", { name: "企业资料" }).getAttribute("title")).toBe("1 批待选用"),
  );
  expect(screen.queryByRole("button", { name: "谁接手了？" })).toBeNull();
  fireEvent.change(lookup, { target: { value: "qa-01" } });
  fireEvent.keyDown(lookup, { key: "Enter" });
  await screen.findByText("获准的演练");
  expect(connections.list).toHaveBeenCalledWith("qa-01", undefined, expect.anything());
  expect(screen.queryByRole("button", { name: /管理查看权限/ })).toBeNull();
  expect(analyze).not.toHaveBeenCalled();
  expect(ask).not.toHaveBeenCalled();
});

it("首页只展示经服务器授权的最近一批及当前进度，略过归档和失效的本地记录", async () => {
  vi.mocked(accounts.session).mockResolvedValue(session(member));
  localStorage.setItem("youju:" + member.id + ":last", "ws_dededede");
  const entry = {
    workspace_id: "ws_01234567",
    batch_seq: 2,
    title: "群记录.csv",
    project: "到账核对",
    practice: false,
    updated_at: "2026-12-27T17:00:00+08:00",
    analyzed: true,
    archived: false,
    pending: 3,
  };
  vi.mocked(conversations.list).mockResolvedValue({
    entries: [{ ...entry, workspace_id: "ws_dededede", archived: true, project: "归档资料" }, entry],
    unreadable: 0,
  });
  const open = vi.spyOn(api, "get").mockResolvedValue(sample());
  render(<Home />);
  const resume = await screen.findByRole("button", { name: "继续上次对话" });
  expect(resume.textContent).toContain("到账核对 · 第 2 批");
  expect(resume.textContent).toContain("3 条待确认");
  expect(resume.textContent).not.toContain("归档资料");
  fireEvent.click(resume);
  await waitFor(() => expect(open).toHaveBeenCalledWith(entry.workspace_id));
});

it("切到新对话后按后退，旧导航不能复活之前的工作区地址或覆盖草稿", async () => {
  const get = vi.spyOn(api, "get");
  render(<Home />);
  const input = await screen.findByRole("textbox", { name: "交代核对任务" });
  fireEvent.change(input, { target: { value: "核对新一批" } });
  act(() => {
    history.pushState(null, "", "/?workspace=ws_aaaa0001&batch=1&view=brief#inbox");
    window.dispatchEvent(new PopStateEvent("popstate"));
  });
  expect(location.search).toBe("");
  expect(location.hash).toBe("#inbox");
  go("workbench");
  expect((screen.getByRole("textbox", { name: "交代核对任务" }) as HTMLTextAreaElement).value).toBe(
    "核对新一批",
  );
  expect(get).not.toHaveBeenCalled();
});
