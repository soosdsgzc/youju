import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import Workbench from "../components/Workbench";
import { api, ApiError, type Workspace } from "../lib/api";
import { connections, type Source, type Delivery, type Inbox } from "../lib/connections";
import { conversations } from "../lib/conversation";
import { sample } from "./sample";

const source: Source = {
  source_id: "12".repeat(8),
  name: "项目服务台",
  scope: "both",
  enabled: true,
  version: 1,
  received: 0,
  last_received: null,
};
const delivery: Delivery = {
  receipt_id: "ef".repeat(16),
  source_id: source.source_id,
  name: source.name,
  batch_id: "shared-19",
  project: "交付演练",
  received_at: "2026-12-27T12:00:00+08:00",
  task_count: 1,
  message_count: 1,
  workspace_id: null,
  sample: false,
};
const inbox = (overrides: Partial<Inbox> = {}): Inbox => ({
  endpoint: "http://127.0.0.1:8000/api/connect/v1/batches",
  sources: [source],
  batches: [delivery],
  pending: 1,
  before: null,
  ...overrides,
});
function workspace(): Workspace {
  return {
    ...sample(),
    analysis: null,
    decisions: [],
    company_sources: [
      {
        receipt_id: delivery.receipt_id,
        name: delivery.name,
        reference: delivery.batch_id,
        project: delivery.project,
        sample: false,
        has_tasks: true,
        has_messages: true,
        batch_seq: 1,
      },
    ],
  };
}
const btn = (name: string | RegExp) => screen.getByRole("button", { name });
const click = (name: string | RegExp) => fireEvent.click(btn(name));
const dialog = () => within(screen.getByRole("dialog", { name: "企业资料" }));
const entry = async () => {
  render(<Workbench />);
  click("添加资料");
  click(/企业资料\s*选用已收到的资料/);
  return screen.findByRole("dialog", { name: "企业资料" });
};
function resume(w = workspace()) {
  history.replaceState(null, "", "/?workspace=" + w.workspace_id + "&batch=1&view=brief");
  vi.spyOn(api, "get").mockResolvedValue(w);
  render(<Workbench />);
}
const model = { model: "示范模型", model_target: "本机模型", api_key_configured: true };

beforeEach(() => {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
  history.replaceState(null, "", "/");
  localStorage.removeItem("youju:last");
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  vi.spyOn(conversations, "read").mockResolvedValue({
    batch_id: sample().batch_id,
    question: "",
    steps: [],
    turns: [],
  });
  vi.spyOn(connections, "list").mockResolvedValue(inbox());
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("直接链接只打开资料入口，不会新建来源或读取其他对话", async () => {
  const create = vi.spyOn(connections, "create");
  const open = vi.spyOn(connections, "open");
  vi.mocked(connections.list).mockResolvedValue(inbox({ sources: [], batches: [], pending: 0 }));
  history.replaceState(null, "", "/?panel=connections");
  render(<Workbench />);
  expect(await screen.findByText("把公司的资料接到这里")).toBeTruthy();
  expect(location.search).toBe("");
  expect(dialog().getByRole("link", { name: "下载接入包" }).getAttribute("href")).toBe(
    "/api/connections/kit",
  );
  expect(create).not.toHaveBeenCalled();
  expect(open).not.toHaveBeenCalled();
});

it("从加号创建有范围的来源，展示两种接法和原版样例", async () => {
  const limited: Source = { ...source, scope: "tasks" };
  const list = vi
    .mocked(connections.list)
    .mockResolvedValueOnce(inbox({ sources: [], batches: [], pending: 0 }))
    .mockResolvedValueOnce(inbox({ sources: [limited], batches: [], pending: 0 }))
    .mockResolvedValue(
      inbox({
        sources: [limited],
        batches: [{ ...delivery, message_count: 0, sample: true, batch_id: "example-01" }],
      }),
    );
  const create = vi.spyOn(connections, "create").mockResolvedValue({ source_id: source.source_id });
  const demo = vi
    .spyOn(connections, "sample")
    .mockResolvedValue({ ...delivery, sample: true, duplicate: false, message_count: 0 });
  const open = vi.spyOn(connections, "open");
  const analyze = vi.spyOn(api, "analyze");
  const modal = within(await entry());
  fireEvent.click(await modal.findByRole("button", { name: "添加来源" }));
  const name = modal.getByRole("textbox", { name: "来源名称" });
  fireEvent.change(name, { target: { value: "https://公司内部地址" } });
  expect((btn("创建来源") as HTMLButtonElement).disabled).toBe(true);
  fireEvent.change(name, { target: { value: " 项目服务台 " } });
  fireEvent.click(modal.getByRole("radio", { name: "仅任务表" }));
  click("创建来源");
  await modal.findByText(/等待正式投递/);
  expect(create).toHaveBeenCalledWith(source.name, "tasks");
  expect(modal.getByText(/--example tasks/)).toBeTruthy();
  click("本机 MCP");
  expect(modal.getByText(/mcp_server\.py/)).toBeTruthy();
  expect(modal.queryByText(/YOUJU_CONNECT_TOKEN/)).toBeNull();
  click("试收公开样例");
  await modal.findByText("试收");
  expect(demo).toHaveBeenCalledWith(source.source_id);
  expect(list).toHaveBeenCalledTimes(3);
  expect(open).not.toHaveBeenCalled();
  expect(analyze).not.toHaveBeenCalled();
});

it("先选资料，再看模型和用量，取消后保留首问，明确授权后只分析一次", async () => {
  const w = workspace();
  const open = vi.spyOn(connections, "open").mockResolvedValue(w);
  const analyze = vi.spyOn(api, "analyze").mockResolvedValue({ preview: sample() });
  const health = vi.spyOn(connections, "model").mockResolvedValue(model);
  const modal = within(await entry());
  fireEvent.click(await modal.findByRole("button", { name: /shared-19/ }));
  expect(open).not.toHaveBeenCalled();
  click("添加到对话");
  await screen.findByText("这批资料，想先核对什么？");
  expect(open).toHaveBeenCalledWith(delivery, null);
  expect(health).not.toHaveBeenCalled();
  click("谁接手了？");
  click("开始分析");
  await screen.findByText(/本机模型 · 示范模型/);
  expect(analyze).not.toHaveBeenCalled();
  click("暂不分析");
  expect((screen.getByRole("textbox", { name: "交代核对任务" }) as HTMLTextAreaElement).value).toBe(
    "谁接手了？",
  );
  expect(analyze).not.toHaveBeenCalled();
  click("开始分析");
  await screen.findByText(/本机模型 · 示范模型/);
  click("已获授权，开始分析");
  await waitFor(() => expect(analyze).toHaveBeenCalledTimes(1));
  expect(analyze).toHaveBeenCalledWith(w, [], expect.anything(), "谁接手了？", true);
  expect(health).toHaveBeenCalledTimes(2);
});

it("重开对话时模型配置不可用，拒绝分析且保留资料", async () => {
  vi.spyOn(connections, "model")
    .mockRejectedValueOnce(new Error("offline"))
    .mockResolvedValue({ ...model, api_key_configured: false });
  const analyze = vi.spyOn(api, "analyze");
  resume();
  fireEvent.click(await screen.findByRole("button", { name: "开始分析" }));
  await screen.findByText(/未能核实模型配置/);
  expect((btn("已获授权，开始分析") as HTMLButtonElement).disabled).toBe(true);
  click("暂不分析");
  click("开始分析");
  await screen.findByText(/尚未配置模型凭据/);
  expect((btn("已获授权，开始分析") as HTMLButtonElement).disabled).toBe(true);
  expect(analyze).not.toHaveBeenCalled();
});

it("只收到消息时需先有任务表，搜索和清空不会选用资料", async () => {
  const list = vi
    .mocked(connections.list)
    .mockResolvedValue(inbox({ batches: [{ ...delivery, task_count: 0 }] }));
  const open = vi.spyOn(connections, "open");
  const modal = within(await entry());
  const search = await modal.findByRole("textbox", { name: "搜索企业资料" });
  fireEvent.change(search, { target: { value: "共享" } });
  list.mockResolvedValueOnce(inbox({ batches: [] }));
  click("搜索");
  await modal.findByText(/没有匹配的资料/);
  expect(list).toHaveBeenLastCalledWith("共享", undefined);
  click("清除搜索");
  fireEvent.click(await modal.findByRole("button", { name: /shared-19/ }));
  expect(modal.getByText(/这批只有消息/)).toBeTruthy();
  expect(modal.queryByRole("button", { name: "添加到对话" })).toBeNull();
  expect(open).not.toHaveBeenCalled();
});

it("暂停须二次确认，版本冲突保留提示，刷新后呈现服务端实际状态", async () => {
  const change = vi.spyOn(connections, "change").mockRejectedValue(new ApiError("来源配置已变化，请刷新"));
  const modal = within(await entry());
  await modal.findByText("交付演练");
  click("接入管理");
  click(/项目服务台/);
  click("暂停接收");
  expect(change).not.toHaveBeenCalled();
  click("确认暂停");
  await modal.findByText("来源配置已变化，请刷新");
  expect(change).toHaveBeenCalledWith(source);
  vi.mocked(connections.list).mockResolvedValue(
    inbox({ sources: [{ ...source, enabled: false, version: 2 }] }),
  );
  click("刷新企业资料");
  await modal.findByText("恢复接收");
  expect(modal.queryByText("试收公开样例")).toBeNull();
});

it("全为旧记录时跳过外部分析授权，按本机恢复流程取回结果", async () => {
  const w = { ...workspace(), new_record_count: 0, seen_duplicate_count: 1 };
  const model = vi.spyOn(connections, "model");
  const analyze = vi.spyOn(api, "analyze").mockResolvedValue({ preview: sample() });
  resume(w);
  fireEvent.click(await screen.findByRole("button", { name: "查看已有结果" }));
  await waitFor(() => expect(analyze).toHaveBeenCalledTimes(1));
  expect(analyze.mock.calls[0][4]).toBeUndefined();
  expect(model).not.toHaveBeenCalled();
});

it("只有企业任务表时直接选择同项目消息，保留当前工作区和修订号", async () => {
  const start = workspace();
  const table = {
    ...start,
    files: { ...start.files, chat: null },
    chats: [],
    new_record_count: 0,
    company_sources: start.company_sources?.map((s) => ({ ...s, has_messages: false })),
  };
  const incoming = { ...delivery, receipt_id: "db".repeat(16), task_count: 0 };
  const list = vi.mocked(connections.list).mockResolvedValue(inbox({ batches: [incoming] }));
  const open = vi.spyOn(connections, "open").mockResolvedValue({ ...start, revision: 4 });
  const analyze = vi.spyOn(api, "analyze");
  resume(table);
  fireEvent.click(await screen.findByRole("button", { name: "选择消息" }));
  fireEvent.click(await screen.findByRole("button", { name: /可加入/ }));
  expect(list.mock.calls[0][0]).toBe(delivery.project);
  expect(dialog().getByText(/消息会加入「任务.csv」/)).toBeTruthy();
  click("添加到对话");
  await screen.findByRole("button", { name: "开始分析" });
  expect(open).toHaveBeenCalledWith(incoming, table);
  expect(analyze).not.toHaveBeenCalled();
});
