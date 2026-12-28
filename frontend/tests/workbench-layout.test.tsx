import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Evidence } from "../components/Evidence";
import { Intake } from "../components/Intake";
import { Metrics } from "../components/Metrics";
import { Review } from "../components/Review";
import { sample } from "./sample";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const button = (name: string) => screen.getByRole("button", { name });
const precedes = (a: Element, b: Element) =>
  !!(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);

it("导入始终保留两份文件的位置，已选文件时查看只读示例不离开当前工作区", () => {
  const actions = {
    choose: vi.fn(),
    choosePair: vi.fn(),
    analyze: vi.fn(),
    restart: vi.fn(),
    refresh: vi.fn(),
    needsRefresh: false,
    go: vi.fn(),
    example: vi.fn(),
    busy: false,
    canReplace: true,
  };
  const form = render(<Intake w={null} {...actions} />);
  const controls = () => ["当前任务表", "本批聊天"].map((label) => screen.getByLabelText(label));
  expect(precedes(controls()[0], controls()[1])).toBe(true);
  const w = sample();
  w.analysis = null;
  w.history.has_history = true;
  form.rerender(<Intake w={w} {...actions} />);
  const link = screen.getByRole("link", { name: /查看完整解读/ });
  expect(link.getAttribute("target")).toBe("_blank");
  expect(link.getAttribute("href")).toBe("/example");
  expect(precedes(controls()[1], button("开始分析"))).toBe(true);
  expect(precedes(button("开始分析"), link)).toBe(true);
  fireEvent.click(button("查看上批记录与暂缓提醒"));
  expect(actions.go).toHaveBeenCalledWith("history");
  expect(actions.analyze).not.toHaveBeenCalled();
});

it("调整建议在标题旁，决定按钮排在本次变更与原话之后，未确认时不串入其他操作", () => {
  const w = sample();
  w.decisions[0].evidence_ids.push("S2");
  render(
    <Review
      w={w}
      d={w.decisions[0]}
      busy={false}
      submit={vi.fn()}
      go={vi.fn()}
      split={vi.fn()}
      unlink={vi.fn()}
      undoMerge={vi.fn()}
      error={null}
    />,
  );
  const tools = screen.getByRole("group", { name: "调整建议" });
  const actions = screen.getByRole("group", { name: "核对操作" });
  expect(within(tools).getByRole("button", { name: "分开核对" })).toBeTruthy();
  expect(precedes(tools, screen.getByRole("heading", { level: 1 }))).toBe(true);
  const contexts = screen.getAllByRole("button", { name: "查看上下文" });
  expect(contexts).toHaveLength(2);
  expect(precedes(button("责任人，从甲改为林可"), contexts[0])).toBe(true);
  expect(precedes(contexts[1], actions)).toBe(true);
  expect(
    within(actions)
      .getAllByRole("button")
      .map((b) => b.textContent),
  ).toEqual(["否决", "修改", "暂缓", "确认交接"]);
});

it("长进展和新值完全重复时只展示一份正文，验收提示保留原结论", () => {
  const w = sample();
  const text = "新版清单自测通过，下一步还需要运营同事确认每一列的名称";
  const d = w.decisions[0];
  d.summary = text + "。";
  d.changes = [{ field: "当前安排", before: "开发中", proposed: text, after: "开发中" }];
  const props = {
    w,
    d,
    busy: false,
    submit: vi.fn(),
    go: vi.fn(),
    split: vi.fn(),
    unlink: vi.fn(),
    undoMerge: vi.fn(),
    error: null,
  };
  const view = render(<Review {...props} />);
  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("核对开发进展");
  expect(screen.getAllByText(text)).toHaveLength(1);
  view.rerender(<Review {...props} d={{ ...d, requires_acceptance_confirmation: true }} />);
  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(text);
  expect(button("核对验收")).toBeTruthy();
});

it("两条证据线独立聚焦，窗口变化后不穿过批次标签、换行原话或相互交叉", () => {
  let measure = () => {};
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(callback: () => void) {
        measure = callback;
      }
      observe() {}
      disconnect() {}
    },
  );
  const w = sample();
  const { container } = render(<Evidence w={w} d={w.decisions[0]} />);
  const node = (selector: string) => container.querySelector<HTMLElement>(selector)!;
  const box = (selector: string, x: number, y: number, width: number, height: number) => {
    const el = node(selector);
    const rect = new DOMRect(x, y, width, height);
    Object.defineProperties(el, {
      clientWidth: { configurable: true, value: width },
      getClientRects: { configurable: true, value: () => [rect] },
      getBoundingClientRect: { configurable: true, value: () => rect },
    });
  };
  const paths = () => container.querySelectorAll(".links path").length;
  box(".evidence", 0, 0, 744, 310);
  box(".links", 0, 0, 744, 310);
  box(".quote-meta", 24, 145, 696, 32);
  box(".quote p", 24, 190, 696, 64);
  node(".quote p").style.lineHeight = "32px";
  box("[data-start='0']", 125, 35, 50, 35);
  box("[data-start='1']", 555, 35, 110, 35);
  box("[data-match='0']", 315, 194, 72, 24);
  box("[data-match='1']", 400, 194, 148, 24);
  box(".quote-batch", 555, 150, 48, 22);
  measure();
  expect(paths()).toBe(2);
  expect(container.querySelectorAll(".links circle")).toHaveLength(4);
  fireEvent.click(button("责任人，从甲改为林可"));
  expect(paths()).toBe(1);
  fireEvent.click(button("责任人，从甲改为林可"));
  expect(paths()).toBe(2);
  box(".quote-batch", 316, 150, 70, 22);
  measure();
  expect(paths()).toBe(1);
  box("[data-match='1']", 400, 226, 148, 24);
  measure();
  expect(paths()).toBe(0);
  box(".quote-batch", 555, 150, 48, 22);
  box("[data-match='1']", 128, 194, 148, 24);
  measure();
  expect(paths()).toBe(0);
  box(".evidence", 0, 0, 390, 500);
  box("[data-match='1']", 400, 194, 148, 24);
  measure();
  expect(paths()).toBe(0);
  expect(container.querySelectorAll("mark")).toHaveLength(2);
});

it("用量缺失与真实零值分开，耗时和输入输出顺序在台账与运行明细一致", () => {
  const w = sample();
  const totals = {
    direct_adopted: 0,
    modified: 0,
    rejected: 0,
    deferred: 0,
    changed_fields: 0,
    duplicate_skipped: 0,
    model_calls: 1,
    retries: 0,
    duration_ms: 4710,
    failures: 0,
    input_tokens: 0,
    output_tokens: null,
    cost: null,
  };
  const batch = { batch_id: w.batch_id, batch_seq: 1 };
  w.metrics = {
    totals,
    history_batches: [],
    effort: [],
    current_batch: {
      ...totals,
      ...batch,
      pending: 1,
      message_count: 1,
      file_duplicate_count: 0,
      seen_duplicate_count: 0,
    },
    analysis_runs: [
      {
        ...batch,
        id: "run1",
        timestamp: "2026-12-27T10:00:00",
        status: "success",
        model: "test",
        prompt_version: "test",
        calls: 1,
        retries: 0,
        duration_ms: 4710,
        input_tokens: 0,
        output_tokens: null,
        cost: null,
      },
    ],
  };
  render(<Metrics w={w} busy={false} saveEffort={vi.fn()} error={null} />);
  const ledger = within(screen.getByRole("region", { name: "本批结果与成本" }));
  const runs = within(screen.getByRole("table", { name: "模型运行记录" }));
  expect(ledger.getByText("0 / —")).toBeTruthy();
  expect(ledger.getByText("费用未返回")).toBeTruthy();
  expect(runs.getByText("0 / —")).toBeTruthy();
  expect(runs.getByText("4.7 秒")).toBeTruthy();
  expect(runs.getByText("—")).toBeTruthy();
});

it("用时对比只在确认质量后显示净节时，填写过程不自动保存", () => {
  const save = vi.fn();
  render(<Metrics w={sample()} busy={false} saveEffort={save} error={null} />);
  fireEvent.change(screen.getByLabelText("核对 手工人分钟"), { target: { value: "18" } });
  fireEvent.change(screen.getByLabelText("核对 工具人分钟"), { target: { value: "3.5" } });
  expect(screen.getByText("暂不计算")).toBeTruthy();
  fireEvent.click(screen.getByRole("checkbox", { name: /质量已达标/ }));
  expect(screen.getByText("+14.5 人分钟")).toBeTruthy();
  expect(save).not.toHaveBeenCalled();
});
