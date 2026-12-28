import {
  act,
  cleanup,
  fireEvent,
  render,
  renderHook,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useJournal } from "../components/dialogue/useJournal";
import Workbench from "../components/Workbench";
import { api, ApiError } from "../lib/api";
import { conversations, type Journal } from "../lib/conversation";
import { sample } from "./sample";

const at = "2026-12-27T10:20:30+08:00";
const book = (overrides: Partial<Journal> = {}): Journal => ({
  batch_id: sample().batch_id,
  question: "",
  steps: [],
  turns: [],
  ...overrides,
});
const button = (name: string | RegExp) => screen.getByRole("button", { name });
const click = (name: string | RegExp) => fireEvent.click(button(name));
const text = (label: string, value: string) =>
  fireEvent.change(screen.getByRole("textbox", { name: label }), { target: { value } });
const answer = {
  kind: "change" as const,
  title: "建议由林可接手。",
  lines: [{ text: "目前还是甲。", evidence_ids: ["S1"] }],
  draft: "",
};
function restore(w = sample()) {
  history.replaceState(null, "", "/?workspace=" + w.workspace_id + "&batch=1&view=brief");
  vi.spyOn(api, "get").mockResolvedValue(w);
  render(<Workbench />);
}

beforeEach(() => {
  history.replaceState(null, "", "/");
  localStorage.removeItem("youju:last");
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  vi.spyOn(conversations, "read").mockResolvedValue(book());
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

it("首页的加号展示三种添加方式，输入法回车和换行不会误发", async () => {
  const run = vi.spyOn(api, "analyze");
  render(<Workbench />);
  const field = screen.getByRole("textbox", { name: "交代核对任务" });
  text("交代核对任务", "谁接手了？");
  fireEvent.keyDown(field, { key: "Enter", isComposing: true, keyCode: 229 });
  fireEvent.keyDown(field, { key: "Enter", shiftKey: true });
  expect(screen.queryByRole("dialog")).toBeNull();
  click("添加资料");
  const modal = within(await screen.findByRole("dialog", { name: "添加资料" }));
  for (const name of [/当前任务表/, /聊天记录/, /两份一起添加/, /载入两份示例/])
    expect(modal.getByRole("button", { name })).toBeTruthy();
  expect(run).not.toHaveBeenCalled();
});

it("示例保留首问、引用和回放，暂停或定位不会启动新推理", async () => {
  const practice = vi.spyOn(conversations, "practice").mockResolvedValue({ ...sample(), practice: true });
  const analyze = vi.spyOn(api, "analyze");
  vi.mocked(conversations.read).mockResolvedValue(book({ question: "谁接手了？", opening: answer }));
  render(<Workbench />);
  click("谁接手了？");
  click("体验示例");
  expect(await screen.findByText(answer.title)).toBeTruthy();
  expect(practice).toHaveBeenCalledWith("谁接手了？");
  click("查看项目负责人原话 S1");
  expect(within(screen.getByRole("dialog")).getByText(/改由林可接手/)).toBeTruthy();
  click("关闭");
  click("回放执行");
  click("暂停");
  click(/核实风险/);
  expect(screen.getByText(/回放已暂停 · 第 3 步/)).toBeTruthy();
  click("看结果");
  expect(button("确认交接")).toBeTruthy();
  expect(analyze).not.toHaveBeenCalled();
});

it("执行中可排队或撤回，失败后仍可管理问题，不会自动重跑", async () => {
  const w = { ...sample(), analysis: null };
  const pending = Promise.withResolvers<{ preview: ReturnType<typeof sample> }>();
  const analyze = vi.spyOn(api, "analyze").mockReturnValue(pending.promise);
  let journal = book();
  vi.mocked(conversations.read).mockImplementation(async () => journal);
  const ask = vi.spyOn(conversations, "ask").mockImplementation(async (_, q, id, withdraw) => {
    journal = book({ turns: withdraw ? [] : [{ at, id: id!, question: q }] });
    return journal;
  });
  restore(w);
  const start = await screen.findByRole("button", { name: "开始分析" });
  fireEvent.keyDown(screen.getByRole("textbox", { name: "交代核对任务" }), { key: "Enter" });
  expect(analyze).not.toHaveBeenCalled();
  fireEvent.click(start);
  expect(screen.getByRole("timer")).toBeTruthy();
  text("继续提问", "谁负责？");
  click("发送问题");
  await screen.findByRole("button", { name: "撤回第 1 个问题" });
  const id = ask.mock.calls[0][2];
  click("撤回第 1 个问题");
  await waitFor(() => expect(screen.queryByText("谁负责？")).toBeNull());
  expect(ask).toHaveBeenLastCalledWith(w, "", id, true);
  text("继续提问", "帮我回复客户");
  click("发送问题");
  await screen.findByRole("button", { name: "撤回第 1 个问题" });
  await act(async () => pending.reject(new ApiError("核对未通过", "MODEL_OUTPUT_INVALID", 502)));
  expect(screen.getByText(/已保留的追问/)).toBeTruthy();
  click("撤回第 1 个问题");
  await waitFor(() => expect(screen.queryByText(/已保留的追问/)).toBeNull());
  expect(analyze).toHaveBeenCalledTimes(1);
});

it("点确认后留在同一对话，撤销可恢复原建议", async () => {
  const w = sample(),
    done = sample();
  done.revision++;
  done.decisions[0].state = "confirmed";
  done.counts = { ...done.counts, pending: 0, confirmed: 1 };
  const decide = vi
    .spyOn(api, "decide")
    .mockResolvedValueOnce({ preview: done })
    .mockResolvedValueOnce({ preview: { ...w, revision: 5 } });
  restore(w);
  fireEvent.click(await screen.findByRole("button", { name: "看原话" }));
  expect(screen.getByText(/逐字段核对与调整/)).toBeTruthy();
  click("确认交接");
  expect(await screen.findByText(/条建议已全部处理/)).toBeTruthy();
  expect(location.search).toContain("view=brief");
  click("撤销");
  await screen.findByRole("button", { name: "确认交接" });
  expect(decide.mock.calls.map(([state, id, op]) => [state.revision, id, op.action])).toEqual([
    [3, "K7", "confirm"],
    [4, "K7", "undo"],
  ]);
});

it("展开历史回答展示原来的依据，切换到已归档批次不能改表", async () => {
  const w = sample(),
    next = { ...w, batch_id: w.workspace_id + "-b2", batch_seq: 2 };
  const entry = {
    workspace_id: w.workspace_id,
    batch_seq: 1,
    title: "四月记录.csv",
    updated_at: at,
    practice: false,
    archived: true,
    analyzed: true,
    pending: 0,
  };
  const journal = book({
    archive: w,
    turns: [{ id: "frozen-turn", question: "当时谁负责？", answer, at, answered_at: at }],
  });
  vi.spyOn(conversations, "list").mockResolvedValue({ entries: [entry], unreadable: 0 });
  vi.mocked(conversations.read).mockImplementation(async (item) =>
    item.batch_seq === 1 ? journal : book({ batch_id: next.batch_id }),
  );
  const run = vi.spyOn(api, "analyze");
  render(<Workbench />);
  click("历史对话");
  fireEvent.click(await screen.findByRole("button", { name: /四月记录/ }));
  const archive = within(await screen.findByRole("dialog", { name: /只读归档/ }));
  fireEvent.click(archive.getByText(/当时谁负责/));
  expect(archive.getByText(answer.title)).toBeTruthy();
  expect(archive.queryByRole("button", { name: "确认交接" })).toBeNull();
  expect(run).not.toHaveBeenCalled();
});

it("分析比追问请求先返回时，旧的排队状态不能覆盖已完成的回答", async () => {
  const w = sample();
  const queued = { id: "question-1", question: "谁接手了？", at };
  const latest = book({ turns: [{ ...queued, answer, answered_at: at }] });
  const response = Promise.withResolvers<Journal>();
  const send = vi.spyOn(conversations, "ask").mockReturnValue(response.promise);
  const { result, rerender } = renderHook(
    ({ running }) => useJournal(running ? { ...w, analysis: null } : w, running),
    { initialProps: { running: true } },
  );
  await waitFor(() => expect(result.current.journal).toBeDefined());
  act(() => {
    void result.current.post(queued.question);
  });
  vi.mocked(conversations.read).mockResolvedValue(latest);
  rerender({ running: false });
  await act(async () => response.resolve(book({ turns: [queued] })));
  await waitFor(() => expect(result.current.journal?.turns[0].answer).toEqual(answer));
  expect(send).toHaveBeenCalledTimes(1);
});

it("追问网络中断后手动重试同一问题，使用相同编号避免重复保存", async () => {
  const w = sample();
  const send = vi
    .spyOn(conversations, "ask")
    .mockRejectedValueOnce(new ApiError("连接中断", "NETWORK"))
    .mockResolvedValueOnce(book());
  const { result } = renderHook(() => useJournal(w, false));
  await waitFor(() => expect(result.current.journal).toBeDefined());
  await act(async () => {
    await result.current.post("谁接手了？");
  });
  expect(result.current.error).toBe("连接中断");
  await act(async () => {
    await result.current.post("谁接手了？");
  });
  expect(send.mock.calls[1][2]).toBe(send.mock.calls[0][2]);
  expect(result.current.error).toBe("");
});

it("首页右上只保留历史对话与新对话，不在页头展示配色开关", () => {
  render(<Workbench />);
  const header = within(screen.getByRole("banner"));
  expect(header.getAllByRole("button").map((b) => b.getAttribute("aria-label"))).toEqual([
    "历史对话",
    "新对话",
  ]);
  expect(header.queryByText(/深墨黑|哑光陶棕/)).toBeNull();
  expect(button("收起进度")).toBeTruthy();
});

it("工作区工具保留个人配色，关闭后页面跟随，未分析或改表", async () => {
  const analyze = vi.spyOn(api, "analyze");
  const decide = vi.spyOn(api, "decide");
  restore();
  await screen.findByRole("button", { name: "回放执行" });
  expect(screen.queryByLabelText("主按钮配色")).toBeNull();
  click("打开工作区菜单");
  const tools = within(await screen.findByRole("dialog", { name: "工作区工具" }));
  expect(tools.getByRole("radiogroup", { name: "主按钮配色" })).toBeTruthy();
  fireEvent.click(tools.getByRole("radio", { name: "哑光陶棕" }));
  fireEvent.click(tools.getByRole("button", { name: "关闭" }));
  expect(screen.getByRole("banner").parentElement?.getAttribute("data-dialogue")).toBe("clay");
  expect(screen.queryByLabelText("主按钮配色")).toBeNull();
  click("工作区工具");
  const compact = screen.getByRole<HTMLSelectElement>("combobox", { name: "主按钮配色" });
  expect(compact.value).toBe("clay");
  fireEvent.change(compact, { target: { value: "ink" } });
  expect(screen.getByRole("banner").parentElement?.getAttribute("data-dialogue")).toBe("ink");
  expect(analyze).not.toHaveBeenCalled();
  expect(decide).not.toHaveBeenCalled();
});

it("新对话不会暗示示例日期，带上本批任务编号后也不会显示旧草稿", async () => {
  render(<Workbench />);
  expect(screen.queryByRole("button", { name: /18\s*日/ })).toBeNull();
  click("有哪些风险？");
  expect((screen.getByRole("textbox", { name: "交代核对任务" }) as HTMLTextAreaElement).value).toBe(
    "有哪些风险？",
  );
  click("新对话");
  expect((screen.getByRole("textbox", { name: "交代核对任务" }) as HTMLTextAreaElement).value).toBe("");
});

it("历史支持组合筛选项目、文件和批次号，清除筛选后恢复", async () => {
  const row = {
    workspace_id: sample().workspace_id,
    batch_seq: 1,
    title: "群聊.csv",
    table: "出库明细.csv",
    project: "华南交付",
    references: ["south-04"],
    updated_at: at,
    practice: false,
    archived: false,
    analyzed: true,
    pending: 2,
  };
  vi.spyOn(conversations, "list").mockResolvedValue({
    entries: [
      row,
      {
        ...row,
        workspace_id: "ws_aaaaaaa1",
        project: "华北交付",
        references: ["north-04"],
        pending: 0,
        exported: true,
      },
      {
        ...row,
        workspace_id: "ws_aaaaaaa2",
        project: "华东交付",
        references: ["east-04"],
        pending: 0,
        analyzed: false,
        has_chat: false,
      },
    ],
    unreadable: 0,
  });
  render(<Workbench />);
  click("历史对话");
  const search = await screen.findByRole("searchbox", { name: "搜索历史对话" });
  click("待确认");
  expect(button(/华南交付/).textContent).toContain("2 条待确认");
  expect(screen.queryByRole("button", { name: /华北交付/ })).toBeNull();
  fireEvent.change(search, { target: { value: "NORTH-04" } });
  click("清除筛选");
  fireEvent.change(search, { target: { value: "north-04" } });
  expect(button(/华北交付/).textContent).toContain("已生成交接文件");
  expect(screen.queryByRole("button", { name: /华南交付/ })).toBeNull();
  fireEvent.change(search, { target: { value: "出库明细" } });
  click("未核对");
  expect(button(/华东交付/).textContent).toContain("待补聊天记录");
});

it("追问显示承接的任务，其他任务的风险不提供客户回复快捷操作", async () => {
  const w = sample();
  w.risks = [
    { id: "r1", origin: "current", task_id: "T-5", summary: "客户承诺与实际排期不符", evidence_ids: [] },
  ];
  vi.mocked(conversations.read).mockResolvedValue(
    book({
      turns: [
        {
          id: "follow-3",
          question: "为什么？",
          answer: { ...answer, focus_id: "T-3", inherited: true },
          at,
          answered_at: at,
        },
      ],
    }),
  );
  restore(w);
  await screen.findByText("接着看 T-3 · 打包凭证");
  expect(button("这项谁跟进？")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "帮我回复客户" })).toBeNull();
});

it("成员可在原表和聊天中组合查找，不向模型提交敏感搜索词", async () => {
  const w = { ...sample(), analysis: null, decisions: [], counts: { ...sample().counts, pending: 0 } };
  const analyze = vi.spyOn(api, "analyze");
  const ask = vi.spyOn(conversations, "ask");
  restore(w);
  fireEvent.click(await screen.findByRole("button", { name: "查看当前任务表 · 任务.csv" }));
  const input = screen.getByRole("searchbox", { name: "搜索原任务表" });
  fireEvent.change(input, { target: { value: "t-3 甲" } });
  expect(screen.getByRole("dialog").querySelector("mark")?.textContent).toBe("T-3");
  fireEvent.change(input, { target: { value: "林可" } });
  expect(screen.getByText("没有匹配的任务。")).toBeTruthy();
  click("清除搜索");
  expect(screen.getByText("打包凭证")).toBeTruthy();
  click("关闭");
  click("查看聊天记录 · 消息.csv");
  fireEvent.change(screen.getByRole("searchbox", { name: "搜索聊天记录" }), {
    target: { value: "项目负责人 林可" },
  });
  expect(screen.getByRole("dialog").querySelectorAll("mark").length).toBe(2);
  expect(analyze).not.toHaveBeenCalled();
  expect(ask).not.toHaveBeenCalled();
});

it("旧回答标明回答时间，主动查看当前安排按对应任务重新查，不自动发问", async () => {
  const w = sample();
  const prior = book({
    turns: [
      {
        id: "previous",
        question: "谁接手？",
        revision: w.revision - 1,
        answer: { ...answer, focus_id: "T-3" },
        at,
        answered_at: at,
      },
    ],
  });
  const ask = vi.spyOn(conversations, "ask").mockResolvedValue(prior);
  vi.mocked(conversations.read).mockResolvedValue(prior);
  restore(w);
  await screen.findByText(/的回答 · 此后有新操作/);
  expect(ask).not.toHaveBeenCalled();
  click("查看当前安排");
  await waitFor(() =>
    expect(ask).toHaveBeenCalledWith(w, "T-3 现在有哪些变更？", expect.any(String), false),
  );
});
