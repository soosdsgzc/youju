import { act, cleanup, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { Review } from "../components/Review";
import { ExportDialog } from "../components/Results";
import { Followups } from "../components/Followups";
import { Summary } from "../components/Summary";
import Workbench from "../components/Workbench";
import { Navigation } from "../components/Navigation";
import { Waiting } from "../components/Intake";
import { Pages, Quotes } from "../components/Common";
import { useWorkspace } from "../components/useWorkspace";
import { api, ApiError, preview, sortUploads } from "../lib/api";
import { findings, reportSections, reportText } from "../lib/assistant";
import { acceptanceProof, hasAcceptanceClaim, leadApproves, quote } from "../lib/review";
import { sample } from "./sample";
import analysis from "../app/example/analysis.json";

const taskFile = (history = false) =>
  new File(
    ['\uFEFF"编号",工作项,责任人,当前安排,截止日,验收条件' + (history ? ",核对记录" : "") + "\r\n"],
    "进度.csv",
  );
const chatFile = () => new File(["编号,时间,来源,内容\n"], "记录.CSV");
const button = (name: string | RegExp) => screen.getByRole("button", { name }) as HTMLButtonElement;
const fixture = () => preview.parse({ ...sample(), ...analysis, evidence_keys: {} });
beforeEach(() => {
  history.replaceState(null, "", "/");
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
  HTMLElement.prototype.scrollIntoView = vi.fn();
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it("只在模型分析期间显示实际等待时间，恢复和暂缓时停止计时", () => {
  vi.useFakeTimers();
  const w = sample();
  const stop = vi.fn();
  const view = render(<Waiting w={w} stop={stop} />);
  expect(screen.getByRole("timer").textContent).toBe("已等待 0 秒");
  act(() => vi.advanceTimersByTime(63000));
  expect(screen.getByRole("timer").textContent).toBe("已等待 1 分 3 秒");
  expect(screen.getByRole("timer").getAttribute("aria-live")).toBe("off");
  fireEvent.click(button("停止等待"));
  expect(stop).toHaveBeenCalledTimes(1);
  view.rerender(<Waiting w={{ ...w, new_record_count: 0 }} stop={stop} />);
  expect(screen.queryByRole("timer")).toBeNull();
  expect(vi.getTimerCount()).toBe(0);
  view.rerender(<Waiting w={w} savingDeferrals stop={stop} />);
  expect(screen.queryByRole("timer")).toBeNull();
});

it.each([true, false])("识别两份反序文件且不依赖文件名，含历史 %s", async (history) => {
  const t = taskFile(history);
  const c = chatFile();
  const [table, chat] = await sortUploads([c, t]);
  expect(table).toBe(t);
  expect(chat).toBe(c);
  await expect(sortUploads([c, chatFile()])).rejects.toMatchObject({ code: "FILE" });
  await expect(sortUploads([t, t, c])).rejects.toMatchObject({ code: "FILE" });
});

it("新工作区一次拖两份文件只导入一次，不触发分析", async () => {
  const t = taskFile(),
    c = chatFile();
  const imported = vi.spyOn(api, "importFiles").mockResolvedValue({ ...sample(), analysis: null });
  const model = vi.spyOn(api, "analyze");
  render(<Workbench />);
  const input = screen.getByLabelText("本批聊天");
  fireEvent.drop(input, { dataTransfer: { files: [c, t], types: ["Files"] } });
  await waitFor(() => expect(imported).toHaveBeenCalledWith(t, c));
  expect(imported).toHaveBeenCalledTimes(1);
  expect(button("开始分析").disabled).toBe(false);
  expect(model).not.toHaveBeenCalled();
});

it("追加聊天包含修订号，混合采用和暂缓没有重复发送旧版参数", async () => {
  const w = sample();
  const send = vi
    .fn()
    .mockResolvedValueOnce(Response.json(w))
    .mockResolvedValueOnce(Response.json({ preview: w }));
  vi.stubGlobal("fetch", send);
  await api.importFiles(w.workspace_id, chatFile(), w.revision);
  expect(send.mock.calls[0][1].body.get("revision")).toBe(String(w.revision));
  const choices = [
    { record_id: "S1", action: "adopt" as const },
    { record_id: "S2", action: "defer" as const, reason: "等待复核" },
  ];
  await api.analyze(w, choices, new AbortController().signal);
  expect(JSON.parse(send.mock.calls[1][1].body)).toEqual({
    workspace_id: w.workspace_id,
    revision: w.revision,
    confirm_corrections: [],
    correction_decisions: choices,
  });
});

it("另一个窗口正在分析时只轮询读取结果，不重复提交", async () => {
  const w = fixture();
  history.replaceState(null, "", "/?workspace=" + w.workspace_id);
  const previous = { ...w, analysis: null, decisions: [], write_in_progress: true };
  const read = vi
    .spyOn(api, "get")
    .mockResolvedValueOnce(previous)
    .mockResolvedValueOnce(previous)
    .mockResolvedValue({ ...w, revision: w.revision + 1, write_in_progress: false });
  const analyze = vi.spyOn(api, "analyze");
  vi.useFakeTimers();
  const { result } = renderHook(() => useWorkspace());
  await act(async () => {
    await vi.advanceTimersByTimeAsync(0);
  });
  expect(result.current.w?.write_in_progress).toBe(true);
  await act(async () => {
    await result.current.analyze([]);
    await vi.advanceTimersByTimeAsync(2000);
  });
  expect(read).toHaveBeenCalledTimes(2);
  await act(async () => {
    await vi.advanceTimersByTimeAsync(2000);
  });
  expect(result.current.view).toBe("brief");
  expect(result.current.w?.revision).toBe(w.revision + 1);
  await act(async () => {
    await vi.advanceTimersByTimeAsync(6000);
  });
  expect(read).toHaveBeenCalledTimes(3);
  expect(analyze).not.toHaveBeenCalled();
});

it("模型失败后保留每一条同号更正的处置选择与暂缓原因", async () => {
  const w = sample();
  history.replaceState(null, "", "/?workspace=" + w.workspace_id);
  w.analysis = null;
  w.new_record_count = 0;
  w.changed_records = ["S1", "S2"].map((id) => ({
    id,
    evidence_key: id + "@new",
    old_quote: null,
    new_record: { ...w.chats[0], 编号: id },
    old_decision_summaries: [],
  }));
  vi.spyOn(api, "get").mockResolvedValue(w);
  vi.spyOn(api, "analyze").mockRejectedValue(new ApiError("未生成可用建议", "MODEL_ERROR", 502));
  render(<Workbench />);
  const adopts = await screen.findAllByRole("button", { name: "采用更正" });
  fireEvent.click(adopts[0]);
  fireEvent.click(screen.getAllByRole("button", { name: "暂缓更正" })[1]);
  fireEvent.change(screen.getByPlaceholderText(/旧编号新内容/), { target: { value: "还要等客户回复" } });
  fireEvent.click(button("开始分析"));
  expect(await screen.findByText("未生成可用建议")).toBeTruthy();
  expect(screen.getByDisplayValue("还要等客户回复")).toBeTruthy();
  expect(button("开始分析").disabled).toBe(false);
});

it.each([
  "T-3 已验收？",
  "T-3 已验收?",
  "T-3 可以验收了",
  "T-3 预计明天验收完成",
  "T-3 开发中，T-2 已验收。",
  "T-3 如果核对正确，就确认验收通过。",
  "T-3 已验收，对吗？",
])("疑问、计划、别的任务不会解锁验收 %s", (text) => {
  const w = sample();
  expect(leadApproves({ ...quote(w, "S1"), content: text }, w.tasks[0])).toBe(false);
});

it("一条决定下，给责任人引用的验收原话不能借给当前安排", () => {
  const w = sample(),
    d = w.decisions[0];
  w.chats[0].内容 = "T-3 两项条件已核对，我确认验收通过。";
  w.chats.push({ ...w.chats[0], 编号: "S2", 内容: "T-3 在核对。" });
  d.evidence_ids.push("S2");
  d.changes[1] = { ...d.changes[1], field: "当前安排", proposed: "已验收", evidence_ids: ["S2"] };
  expect(acceptanceProof(w, d)).toEqual([]);
  d.changes[1].evidence_ids = ["S1"];
  expect(acceptanceProof(w, d)).toEqual(["S1"]);
});

it("原始编号包含 @ 时不会被截成更正版本", () => {
  const w = sample();
  w.chats[0].编号 = "ref@billing.example";
  render(<Quotes w={w} ids={["ref@billing.example"]} />);
  expect(screen.getByText("ref@billing.example")).toBeTruthy();
  expect(screen.queryByText(/· 更正/)).toBeNull();
});

it("千项任务只呈现一页，搜索支持编号、工作项、责任人并能跳转最后一项", () => {
  const w = sample();
  w.tasks = Array.from({ length: 1000 }, (_, i) => ({
    ...w.tasks[0],
    编号: "TASK-" + i,
    工作项: "客户核验" + i,
    责任人: i === 999 ? "王明" : "林川",
  }));
  const go = vi.fn();
  render(
    <Navigation
      w={w}
      view="brief"
      go={go}
      busy={false}
      analyzing={false}
      refresh={vi.fn()}
      restart={vi.fn()}
      exportFiles={vi.fn()}
      help={vi.fn()}
    />,
  );
  expect(document.querySelectorAll(".rail-task").length).toBe(6);
  const search = screen.getByRole("searchbox");
  for (const value of ["task-999", "客户核验999", "王明"]) {
    fireEvent.change(search, { target: { value } });
    expect(screen.getByText("找到 1 项任务")).toBeTruthy();
  }
  fireEvent.keyDown(search, { key: "Enter" });
  expect(go).toHaveBeenCalledWith("results", "TASK-999", undefined);
});

it("从具体跟进返回 AI 助理，保留问题和负责人筛选", async () => {
  const w = fixture();
  history.replaceState(null, "", "/?workspace=" + w.workspace_id);
  vi.spyOn(api, "get").mockResolvedValue(w);
  render(<Workbench />);
  fireEvent.click(await screen.findByRole("button", { name: "谁要跟进？" }));
  fireEvent.click(button("客服 1"));
  fireEvent.click(button("去跟进"));
  expect(document.activeElement?.textContent).toContain("客服");
  fireEvent.click(button("返回 AI 助理"));
  expect(button("谁要跟进？").getAttribute("aria-pressed")).toBe("true");
  expect(button("客服 1").getAttribute("aria-pressed")).toBe("true");
  expect(location.search).not.toContain(encodeURIComponent("客服"));
});

it("跟进数量减少后分页仍然显示可用记录", () => {
  const list = Array.from({ length: 9 }, (_, i) => <p key={i}>记录{i}</p>);
  const v = render(
    <Pages size={8} startAt={8}>
      {list}
    </Pages>,
  );
  expect(screen.getByText("记录8")).toBeTruthy();
  v.rerender(
    <Pages size={8} startAt={8}>
      {list.slice(0, 8)}
    </Pages>,
  );
  expect(screen.getByText("记录0")).toBeTruthy();
});

it("汇报预览与复制内容共用分段，暂缓的建议只出现一次", async () => {
  const w = fixture();
  w.decisions[0].state = "deferred";
  w.decisions[0].reason = "请同事复核交接范围";
  const data = findings(w);
  const text = reportText(w, data);
  expect(text.match(/请同事复核交接范围/g)).toHaveLength(1);
  history.replaceState(null, "", "/?workspace=" + w.workspace_id);
  vi.spyOn(api, "get").mockResolvedValue(w);
  render(<Workbench />);
  fireEvent.click(await screen.findByRole("button", { name: "整理进展汇报" }));
  const body = within(screen.getByRole("article", { name: "汇报正文" }));
  for (const s of reportSections(w, data).sections) {
    expect(body.getByRole("heading", { name: s.heading })).toBeTruthy();
    expect(text).toContain(s.heading);
  }
});

it.each(["T-3 请确认验收。", "T-3 拟通过验收。", "T-3-A 已验收。", "T-3 有望验收通过。"])(
  "请示、预测或带后缀的其他编号不可借用 %s",
  (text) => {
    const w = sample();
    expect(leadApproves({ ...quote(w, "S1"), content: text }, w.tasks[0], w.tasks)).toBe(false);
  },
);
it.each([
  ["已验收，下周怎么安排？", true],
  ["已验收，如果需要请通知。", true],
  ["是否已验收？", false],
  ["我已验收，对吗？", false],
  ["如果核对正确，就确认验收通过。", false],
])("结论与后续问题分开判断 %s", (text, expected) => {
  expect(hasAcceptanceClaim(text as string)).toBe(expected);
});

it("新的工作区修订必须重新勾选验收依据", () => {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
  const w = sample();
  w.chats[0].内容 = "T-3 我确认验收通过。";
  const d = w.decisions[0];
  d.requires_acceptance_confirmation = true;
  d.changes = [{ field: "当前安排", before: "核实中", proposed: "已验收", after: "核实中" }];
  const props = {
    d,
    busy: false,
    error: null,
    go: vi.fn(),
    submit: vi.fn(),
    split: vi.fn(),
    unlink: vi.fn(),
    undoMerge: vi.fn(),
  };
  const v = render(<Review {...props} w={w} />);
  fireEvent.click(button("核对验收"));
  fireEvent.click(screen.getByRole("checkbox"));
  expect(button("确认验收").disabled).toBe(false);
  v.rerender(<Review {...props} w={{ ...w, revision: w.revision + 1 }} />);
  expect(button("确认验收").disabled).toBe(true);
});

it("全部更正暂缓时不承诺调用模型，保存后显示跳过原因", async () => {
  const w = fixture();
  history.replaceState(null, "", "/?workspace=" + w.workspace_id);
  w.analysis = null;
  w.new_record_count = 0;
  w.changed_records = [
    { id: "S1", evidence_key: "S1@new", old_quote: null, new_record: w.chats[0], old_decision_summaries: [] },
  ];
  vi.spyOn(api, "get").mockResolvedValue(w);
  const done = {
    ...w,
    analysis: { status: "skipped" as const },
    deferred_corrections: [
      {
        record_id: "S1",
        evidence_key: "S1@new",
        new_fingerprint: "xy",
        old_fingerprints: ["zz"],
        reason: "等待复核",
        state: "deferred" as const,
        origin: "current" as const,
      },
    ],
  };
  const promise = Promise.withResolvers<{ preview: typeof w }>();
  vi.spyOn(api, "analyze").mockReturnValue(promise.promise);
  render(<Workbench />);
  fireEvent.click(await screen.findByRole("button", { name: "暂缓更正" }));
  fireEvent.change(screen.getByPlaceholderText(/旧编号新内容/), { target: { value: "等待复核" } });
  expect(screen.getByText(/仅在本机保存暂缓决定/)).toBeTruthy();
  fireEvent.click(button("保存暂缓决定"));
  expect(screen.getByText("正在保存暂缓决定")).toBeTruthy();
  expect(screen.queryByText(/正在等待模型/)).toBeNull();
  await act(async () => promise.resolve({ preview: done }));
  expect(screen.getByText(/已暂缓 1 条更正，本批未调用模型/)).toBeTruthy();
});

it("未提及的长任务表可分页、筛选并回到对应任务的结果", () => {
  const w = fixture(),
    go = vi.fn();
  w.tasks = Array.from({ length: 40 }, (_, i) => ({ ...w.tasks[0], 编号: "T-" + i, 工作项: "测试单据" + i }));
  w.ai_summary!.unmentioned_task_ids = w.tasks.map((t) => t.编号);
  render(<Summary w={w} go={go} />);
  fireEvent.click(button("为什么没改？"));
  const area = within(screen.getByRole("region", { name: "本批未提及的任务" }));
  expect(area.queryByText(/测试单据39/)).toBeNull();
  fireEvent.click(area.getByRole("button", { name: "下一页" }));
  expect(area.getByText(/测试单据6/)).toBeTruthy();
  fireEvent.change(area.getByRole("searchbox"), { target: { value: "单据39" } });
  fireEvent.click(area.getByRole("button", { name: /测试单据39/ }));
  expect(go).toHaveBeenCalledWith("results", "T-39");
});

it("翻页和搜索原话保留选择，不会提交处理结果", async () => {
  const w = sample(),
    resolve = vi.fn().mockResolvedValue(false);
  w.items = [
    {
      id: "G1",
      kind: "to_create",
      evidence_ids: ["S1"],
      state: "open",
      origin: "current",
      summary: "需要跟进",
    },
  ];
  w.chats = Array.from({ length: 17 }, (_, i) => ({
    ...w.chats[0],
    编号: "S" + (i + 1),
    内容: "待复核的原话" + (i + 1),
  }));
  render(
    <Followups
      w={w}
      risks={false}
      busy={false}
      error={null}
      go={vi.fn()}
      resolve={resolve}
      closeAction={vi.fn()}
      dismissSuggestion={vi.fn()}
      undoMerge={vi.fn()}
    />,
  );
  fireEvent.click(button("记录结果并收起"));
  const area = within(screen.getByRole("dialog"));
  fireEvent.change(area.getByRole("textbox"), { target: { value: "交给李青处理" } });
  fireEvent.click(area.getByText(/关联原话/));
  fireEvent.click(area.getAllByRole("checkbox")[0]);
  fireEvent.click(area.getByRole("button", { name: "下一页" }));
  const input = area.getByRole("searchbox");
  fireEvent.change(input, { target: { value: "原话17" } });
  fireEvent.keyDown(input, { key: "Enter" });
  fireEvent.click(area.getByRole("checkbox"));
  expect(resolve).not.toHaveBeenCalled();
  fireEvent.click(button("确认收起"));
  await waitFor(() => expect(resolve).toHaveBeenCalledWith("G1", "交给李青处理", ["S1", "S17"]));
});

it("大于 5 MB 的七列文件按 UTF-8 字节提示，仍可下载和本机续接", () => {
  const w = sample();
  w.exported = { available: true, snapshot_revision: w.revision, exported_at: "today" };
  w.can_export = true;
  const file = { filename: "示例.csv", media_type: "text/csv", content: "结".repeat(1_800_000) };
  render(
    <ExportDialog
      w={w}
      busy={false}
      error={null}
      close={vi.fn()}
      generate={vi.fn()}
      next={vi.fn()}
      files={{ task_table: file, change_note: { ...file, content: "说明" } }}
    />,
  );
  expect(screen.getByRole("alert").textContent).toContain("超过 5 MB");
  expect(button("下载 CSV").disabled).toBe(false);
  fireEvent.click(screen.getByRole("checkbox"));
  expect(button("继续下一批").disabled).toBe(false);
});
