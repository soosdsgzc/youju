import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { Review } from "../components/Review";
import { Intake } from "../components/Intake";
import { ExportDialog, Results } from "../components/Results";
import { Followups } from "../components/Followups";
import { sample } from "./sample";

beforeEach(() => {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
const button = (name: string) => screen.getByRole("button", { name }) as HTMLButtonElement;
const common = { go: vi.fn(), busy: false, error: null };

describe("intake", () => {
  const props = {
    ...common,
    canReplace: true,
    choose: vi.fn(),
    example: vi.fn(),
    analyze: vi.fn(),
    restart: vi.fn(),
    needsRefresh: false,
    refresh: vi.fn(),
  };
  it("disables analysis on an empty workspace", () => {
    render(<Intake w={null} {...props} />);
    expect(button("开始分析").disabled).toBe(true);
  });
  it("requires a separate adopt or defer choice for each correction", () => {
    const w = sample();
    w.analysis = null;
    w.changed_records = [
      {
        id: "S1",
        old_quote: null,
        new_record: w.chats[0],
        evidence_key: "S1@new",
        old_decision_summaries: [],
      },
    ];
    render(<Intake w={w} {...props} />);
    expect(button("开始分析").disabled).toBe(true);
    fireEvent.click(button("暂缓更正"));
    expect(button("开始分析").disabled).toBe(true);
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "旧编号新内容还需核对" } });
    fireEvent.click(button("开始分析"));
    expect(props.analyze).toHaveBeenCalledWith([
      { record_id: "S1", action: "defer", reason: "旧编号新内容还需核对" },
    ]);
    cleanup();
    render(<Intake w={w} {...props} />);
    fireEvent.click(button("采用更正"));
    fireEvent.click(button("开始分析"));
    expect(props.analyze).toHaveBeenCalledWith([{ record_id: "S1", action: "adopt", reason: undefined }]);
  });
  it("shows the active history instead of a stale first-import warning", () => {
    const w = sample();
    w.analysis = null;
    w.history.has_history = true;
    w.batch_id = "ws_ab1234567890-b2";
    w.warnings = ["任务表只有六列，按无历史任务表载入", "其他说明"];
    w.new_record_count = 0;
    render(<Intake w={w} {...props} />);
    expect(screen.queryByText(/只有六列/)).toBeNull();
    expect(screen.getByText("其他说明")).toBeTruthy();
    expect(button("查看已有结果").disabled).toBe(false);
  });
});

describe("human decisions", () => {
  function review(
    w = sample(),
    split = vi.fn().mockResolvedValue(false),
    unlink = vi.fn().mockResolvedValue(false),
  ) {
    const submit = vi.fn().mockResolvedValue(false);
    render(
      <Review
        {...common}
        w={w}
        d={w.decisions[0]}
        submit={submit}
        split={split}
        unlink={unlink}
        undoMerge={vi.fn().mockResolvedValue(false)}
      />,
    );
    return submit;
  }
  it("keeps an owner and due date together unless verified as separate facts", () => {
    const split = vi.fn().mockResolvedValue(false);
    const submit = review(sample(), split);
    fireEvent.click(button("分开核对"));
    const due = screen.getByRole("combobox", { name: "截止日 所属分组" }) as HTMLSelectElement;
    expect(due.disabled).toBe(true);
    expect(button("拆成 1 条分别核对").disabled).toBe(true);
    fireEvent.click(screen.getByRole("checkbox", { name: /独立的事/ }));
    expect(due.disabled).toBe(false);
    fireEvent.click(button("拆成 2 条分别核对"));
    expect(split).toHaveBeenCalledWith("K7", [["责任人"], ["截止日"]], undefined);
    expect(submit).not.toHaveBeenCalled();
  });
  it("keeps the handoff together and sends the selected reminder group first", () => {
    const w = sample();
    const d = w.decisions[0];
    d.related_decision_id = "K1";
    d.changes.push({ field: "当前安排", before: "开发中", proposed: "自测完成", after: "开发中" });
    const split = vi.fn().mockResolvedValue(false);
    const submit = review(w, split);
    fireEvent.click(button("分开核对"));
    const send = button("拆成 2 条分别核对");
    expect(send.disabled).toBe(true);
    const target = screen.getByRole("combobox", { name: /哪一组继续跟进旧提醒/ });
    fireEvent.change(target, { target: { value: "1" } });
    fireEvent.change(screen.getByRole("textbox"), { target: { value: " 交接与自测分开 " } });
    fireEvent.click(send);
    expect(split).toHaveBeenCalledWith("K7", [["当前安排"], ["责任人", "截止日"]], "交接与自测分开");
    expect(submit).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("checkbox", { name: /独立的事/ }));
    expect(button("拆成 3 条分别核对").disabled).toBe(true);
  });
  it("requires an explicit unlink and keeps the reason on failure", async () => {
    const w = sample();
    w.decisions[0].related_decision_id = "K1";
    const unlink = vi.fn().mockResolvedValue(false);
    const submit = review(w, undefined, unlink);
    fireEvent.click(button("不是同一件事"));
    expect(unlink).not.toHaveBeenCalled();
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "两项独立核对" } });
    fireEvent.click(button("确认不是同一件事"));
    expect(unlink).toHaveBeenCalledWith("K7", "两项独立核对");
    expect(await screen.findByDisplayValue("两项独立核对")).toBeTruthy();
    expect(submit).not.toHaveBeenCalled();
  });
  it("focuses the original quote without submitting a decision", () => {
    const submit = review();
    const owner = button("责任人，从甲改为林可");
    fireEvent.click(owner);
    expect(owner.getAttribute("aria-pressed")).toBe("true");
    expect(document.querySelector("mark:not(.dim)")?.textContent).toBe("林可接手");
    fireEvent.click(owner);
    expect(document.querySelectorAll("mark:not(.dim)").length).toBe(2);
    expect(submit).not.toHaveBeenCalled();
  });
  it("submits the entire handoff as one decision", () => {
    const submit = review();
    fireEvent.click(button("确认交接"));
    expect(submit).toHaveBeenCalledWith("K7", { action: "confirm" });
  });
  it("keeps a failed edit and sends all of the fields with a human reason", async () => {
    const submit = review();
    fireEvent.click(button("修改"));
    const [owner, , reason] = screen.getAllByRole("textbox");
    fireEvent.change(owner, { target: { value: "乙" } });
    expect(button("修改后确认").disabled).toBe(true);
    fireEvent.change(reason, { target: { value: "以最新交接为准" } });
    fireEvent.click(button("修改后确认"));
    expect(submit).toHaveBeenCalledWith(
      "K7",
      expect.objectContaining({
        action: "modify",
        changes: { 责任人: "乙", 截止日: "4 月 10 日" },
        reason: "以最新交接为准",
      }),
    );
    expect(await screen.findByDisplayValue("以最新交接为准")).toBeTruthy();
  });
  it.each(["否决", "暂缓"])("blocks blank reasons for %s", (action) => {
    const submit = review();
    fireEvent.click(button(action));
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "  " } });
    expect(button("确认" + action).disabled).toBe(true);
    expect(submit).not.toHaveBeenCalled();
  });
  it("blocks acceptance edits without evidence", () => {
    review();
    fireEvent.click(button("修改"));
    const [owner, , reason] = screen.getAllByRole("textbox");
    fireEvent.change(owner, { target: { value: "已验收" } });
    fireEvent.change(reason, { target: { value: "开发自测通过" } });
    expect(button("修改后确认").disabled).toBe(true);
    expect(screen.getByRole("alert").textContent).toContain("缺少项目负责人");
  });
  it("requires the explicit checkbox even for a valid lead quote", () => {
    const w = sample();
    w.chats[0].内容 = "T-3 我确认验收通过。";
    w.decisions[0].requires_acceptance_confirmation = true;
    w.decisions[0].changes = [{ field: "当前安排", before: "进行中", proposed: "已验收", after: "进行中" }];
    const submit = review(w);
    fireEvent.click(button("核对验收"));
    expect(button("确认验收").disabled).toBe(true);
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(button("确认验收"));
    expect(submit).toHaveBeenCalledWith(
      "K7",
      expect.objectContaining({ action: "confirm", confirm_acceptance: true }),
    );
  });
});

describe("handover", () => {
  it("blocks export before handling the remaining decisions", () => {
    render(<Results {...common} w={sample()} undo={vi.fn()} exportFiles={vi.fn()} />);
    expect(screen.queryByText("准备导出")).toBeNull();
    expect(screen.getByText("处理完全部建议后才能导出。")).toBeTruthy();
  });
  it("requires a matching revision before proceeding", () => {
    const w = sample();
    w.exported = { available: true, snapshot_revision: 2, exported_at: "yesterday" };
    const data = { content: "a", filename: "a.csv", media_type: "text/csv" };
    render(
      <ExportDialog
        w={w}
        busy={false}
        error={null}
        files={{ task_table: data, change_note: data }}
        close={vi.fn()}
        generate={vi.fn()}
        next={vi.fn()}
      />,
    );
    fireEvent.click(screen.getByRole("checkbox"));
    expect(button("继续下一批").disabled).toBe(true);
  });
  it("collects a disposition without inserting a task", () => {
    const w = sample();
    const resolve = vi.fn().mockResolvedValue(false);
    w.items = [
      {
        id: "G3",
        kind: "to_create",
        evidence_ids: ["S1"],
        state: "open",
        origin: "current",
        summary: "另行安排",
      },
    ];
    render(
      <Followups
        w={w}
        risks={false}
        {...common}
        resolve={resolve}
        closeAction={vi.fn().mockResolvedValue(false)}
        dismissSuggestion={vi.fn().mockResolvedValue(false)}
        undoMerge={vi.fn().mockResolvedValue(false)}
      />,
    );
    fireEvent.click(button("记录结果并收起"));
    expect(button("确认收起").disabled).toBe(true);
    fireEvent.change(within(screen.getByRole("dialog")).getByRole("textbox"), {
      target: { value: "已另行登记" },
    });
    fireEvent.click(button("确认收起"));
    expect(resolve).toHaveBeenCalledWith("G3", "已另行登记", []);
  });
});
