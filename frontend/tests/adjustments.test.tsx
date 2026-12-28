import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { Review } from "../components/Review";
import { History } from "../components/Results";
import { api, preview, type Decision, type Workspace } from "../lib/api";
import { sample } from "./sample";

const version = "S1@abcd1234abcd";
function source() {
  const w = sample();
  w.locked_field_groups = [["责任人", "截止日"]];
  w.regroup_records = [];
  const d = w.decisions[0];
  w.evidence_keys.S1 = version;
  d.evidence_ids = [version, "A1"];
  d.changes.forEach((c) => {
    c.evidence_ids = [version];
  });
  d.related_decision_id = "A";
  const peer: Decision = {
    ...d,
    id: "K8",
    related_decision_id: undefined,
    summary: "自测完成",
    evidence_ids: ["S2"],
    changes: [
      { field: "当前安排", before: "进行中", proposed: "已自测", after: "进行中", evidence_ids: ["S2"] },
    ],
  };
  const old: Decision = {
    ...peer,
    id: "A",
    origin: "history",
    state: "deferred",
    summary: "原提醒",
    evidence_ids: ["A1"],
  };
  w.decisions.push(
    peer,
    old,
    { ...old, id: "B", summary: "交接提醒" },
    { ...old, id: "C", summary: "已解决", resolved_by: "K1" },
    { ...old, id: "D", summary: "其他任务", task_id: "T-4" },
    { ...old, id: "E", summary: "当前批", origin: "current" },
    { ...old, id: "F", summary: "已占用" },
    { ...peer, id: "K9", related_decision_id: "F", summary: "其他字段" },
    { ...peer, id: "K10", task_id: "T-4", summary: "其他待办" },
  );
  return w;
}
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
const open = (w: Workspace = source(), stale = false) => {
  const handlers = {
    submit: vi.fn(),
    split: vi.fn(),
    unlink: vi.fn(),
    undoMerge: vi.fn(),
    go: vi.fn(),
    relationship: vi.fn().mockResolvedValue(false),
    regroup: vi.fn().mockResolvedValue(false),
  };
  render(<Review {...handlers} busy={false} error={null} w={w} d={w.decisions[0]} stale={stale} />);
  return handlers;
};
const pickPeer = () => {
  fireEvent.click(button("合并建议"));
  fireEvent.click(screen.getByRole("checkbox", { name: /K8 自测完成/ }));
};
const type = (el: HTMLElement, value: string) => fireEvent.change(el, { target: { value } });
describe("合并与字段分组", () => {
  it("只发来源字段、精确版本和唯一关联，不提交业务值", () => {
    const { regroup, split, submit } = open();
    expect(screen.queryByRole("button", { name: "分开核对" })).toBeNull();
    pickPeer();
    expect(screen.queryByRole("checkbox", { name: /其他待办/ })).toBeNull();
    expect((screen.getByRole("checkbox", { name: /K9 其他字段/ }) as HTMLInputElement).disabled).toBe(true);
    type(screen.getByLabelText("第 1 条标题"), "交接核对");
    type(screen.getByLabelText(/调整理由/), "  同一安排 ");
    fireEvent.click(button("合并为 1 条"));
    expect(regroup).toHaveBeenCalledExactlyOnceWith({
      decision_ids: ["K7", "K8"],
      reason: "同一安排",
      groups: [
        {
          summary: "交接核对",
          related_decision_id: "A",
          changes: [
            { field: "责任人", evidence_ids: [version] },
            { field: "截止日", evidence_ids: [version] },
            { field: "当前安排", evidence_ids: ["S2"] },
          ],
        },
      ],
    });
    expect(split).not.toHaveBeenCalled();
    expect(submit).not.toHaveBeenCalled();
  });
  it("提醒不同必须分别承接，每条提醒只能选一组", () => {
    const w = source();
    w.decisions[1].related_decision_id = "B";
    const { regroup } = open(w);
    pickPeer();
    expect(button("合并为 1 条").disabled).toBe(true);
    const due = screen.getByLabelText("截止日 所属分组") as HTMLSelectElement;
    expect(due.disabled).toBe(true);
    const progress = screen.getByLabelText("当前安排 所属分组") as HTMLSelectElement;
    type(progress, progress.options[1].value);
    const [first, second] = screen.getAllByLabelText(/哪一组继续跟进旧提醒/) as HTMLSelectElement[];
    type(first, "1");
    expect(second.options[2].disabled).toBe(true);
    expect(button("保存分组").disabled).toBe(true);
    type(second, "0");
    fireEvent.click(button("保存分组"));
    expect(
      regroup.mock.calls[0][0].groups.map((g: { related_decision_id: string }) => g.related_decision_id),
    ).toEqual(["B", "A"]);
  });
  it("缺字段依据时只从该条建议的原话中选，不借用其他组的原话", () => {
    const w = source();
    w.decisions[1].changes[0].evidence_ids = undefined;
    w.decisions[1].evidence_ids = ["S2", "S3"];
    const { regroup } = open(w);
    pickPeer();
    expect(button("合并为 1 条").disabled).toBe(true);
    fireEvent.click(screen.getByText("请为当前安排选择原话"));
    expect(screen.queryByLabelText(/当前安排 依据 S1/)).toBeNull();
    fireEvent.click(screen.getByLabelText("当前安排 依据 S3"));
    fireEvent.click(button("合并为 1 条"));
    expect(regroup.mock.calls[0][0].groups[0].changes.at(-1)).toEqual({
      field: "当前安排",
      evidence_ids: ["S3"],
    });
  });
  it("按建议内共享的原话绑定，不让别的任务锁定本条", () => {
    const w = source();
    w.decisions[0].changes[1].evidence_ids = ["S1"];
    const { regroup } = open(w);
    fireEvent.click(button("分开核对"));
    fireEvent.click(screen.getByRole("checkbox", { name: /两件独立/ }));
    type(screen.getByLabelText(/哪一组继续跟进旧提醒/), "1");
    fireEvent.click(button("拆成 2 条分别核对"));
    const groups = regroup.mock.calls[0][0].groups;
    expect(groups[0].related_decision_id).toBeNull();
    expect(groups[1].related_decision_id).toBe("A");
    expect(groups[1].changes).toEqual([{ field: "截止日", evidence_ids: ["S1"] }]);
  });
  it("版本过期时不允许更换提醒或调整分组", () => {
    open(source(), true);
    expect(button("合并建议").disabled).toBe(true);
    expect(button("更换提醒").disabled).toBe(true);
  });
});
describe("历史暂缓提醒", () => {
  it("改挂只需一次提交，排除跨任务、已解决、同批和占用目标", async () => {
    const { relationship, unlink, submit } = open();
    fireEvent.click(button("更换提醒"));
    expect(button("确认更换").disabled).toBe(true);
    const choices = within(screen.getByRole("dialog")).getAllByRole("radio");
    expect(choices).toHaveLength(2);
    fireEvent.click(screen.getByRole("radio", { name: /交接提醒/ }));
    type(screen.getByLabelText(/调整理由/), "确认属于交接");
    fireEvent.click(button("确认更换"));
    expect(relationship).toHaveBeenCalledExactlyOnceWith("K7", "B", "确认属于交接");
    expect(unlink).not.toHaveBeenCalled();
    expect(submit).not.toHaveBeenCalled();
    expect(await screen.findByDisplayValue("确认属于交接")).toBeTruthy();
  });
  it("解除须明确选择 null，不能隐式改挂", () => {
    const { relationship } = open();
    fireEvent.click(button("更换提醒"));
    fireEvent.click(screen.getByRole("radio", { name: /不是同一件事/ }));
    fireEvent.click(button("解除关联"));
    expect(relationship).toHaveBeenCalledExactlyOnceWith("K7", null, undefined);
  });
  it("尚未关联的建议也能建立关联", () => {
    const w = source();
    delete w.decisions[0].related_decision_id;
    const { relationship } = open(w);
    fireEvent.click(button("关联提醒"));
    expect(screen.queryByRole("radio", { name: /不是同一件事/ })).toBeNull();
    fireEvent.click(screen.getByRole("radio", { name: /原提醒/ }));
    fireEvent.click(button("确认关联"));
    expect(relationship).toHaveBeenCalledExactlyOnceWith("K7", "A", undefined);
  });
  it("旧预览可以解析，重导后的分组和改挂记录可查看", () => {
    const w = sample();
    expect(w.regroup_records).toBeUndefined();
    const rec = {
      id: "RG2",
      batch_id: w.batch_id,
      created_at: "today",
      reason: "同一次交接",
      replaced_decision_ids: ["K2", "K3"],
      decision_ids: ["K7"],
      groups: [
        {
          decision_id: "K7",
          summary: "新安排",
          fields: ["责任人", "截止日"],
          evidence_ids: ["S1"],
          related_decision_id: null,
        },
      ],
      source_decisions: [
        { id: "K2", task_id: "T-3", summary: "原交接提议", evidence_ids: ["S1"] },
        { id: "K3", task_id: "T-3", summary: "原交付日期", evidence_ids: ["S1"] },
      ],
    };
    const data = preview.parse({
      ...w,
      history: { ...w.history, regroup_records: [rec] },
      decisions: [
        {
          ...w.decisions[0],
          origin: "history",
          state: "deferred",
          regroup_from: ["K2", "K3"],
          relationship_history: [
            {
              action: "reassign",
              from_related_decision_id: "A",
              to_related_decision_id: "B",
              reason: "改到交接项",
              at: "today",
              removed_evidence_ids: ["E1"],
            },
          ],
        },
      ],
    });
    render(<History w={data} go={vi.fn()} />);
    expect(screen.getByText(/同一次交接/)).toBeTruthy();
    expect(screen.getByText(/原交接提议/)).toBeTruthy();
    expect(screen.getByText(/改到交接项/)).toBeTruthy();
    expect(screen.getByText(/不再引用/).textContent).toContain("E1");
  });
});
it("重导时可省略分组的空理由和来源状态，工作区内的决定仍要有状态", () => {
  const w = sample();
  const record = {
    id: "RG1",
    decision_ids: ["K7"],
    replaced_decision_ids: ["K1", "K2"],
    groups: [],
    source_decisions: [{ id: "K1", task_id: "T-3", summary: "交付", evidence_ids: ["S1"] }],
  };
  const raw = { ...w, regroup_records: [record], history: { ...w.history, regroup_records: [record] } };
  expect(preview.parse(raw).regroup_records?.[0].id).toBe("RG1");
  expect(preview.safeParse({ ...raw, decisions: [{ ...w.decisions[0], state: undefined }] }).success).toBe(
    false,
  );
});
it("按当前工作区与修订提交两个写接口，显式传 null", async () => {
  const w = sample();
  const send = vi
    .fn()
    .mockResolvedValueOnce(
      Response.json({ preview: w, decision_ids: ["K7"], replaced_decision_ids: ["K1"] }),
    )
    .mockResolvedValueOnce(Response.json({ preview: w }));
  vi.stubGlobal("fetch", send);
  const input = {
    decision_ids: ["K1"],
    groups: [{ changes: [{ field: "当前安排", evidence_ids: ["S2"] }], related_decision_id: null }],
  };
  await api.regroup(w, input);
  await api.relationship(w, "K7", null, "解除");
  const v = { workspace_id: w.workspace_id, revision: w.revision };
  expect(send.mock.calls.map(([url, init]) => [url, JSON.parse(init.body)])).toEqual([
    ["/api/decisions/regroup", { ...input, ...v }],
    ["/api/decisions/relationship", { ...v, decision_id: "K7", related_decision_id: null, reason: "解除" }],
  ]);
});

it("刷新同一建议后保留已填理由，重新核对前不能提交", () => {
  const w = source();
  const handlers = {
    busy: false,
    error: null,
    submit: vi.fn(),
    split: vi.fn(),
    unlink: vi.fn(),
    go: vi.fn(),
    undoMerge: vi.fn(),
    relationship: vi.fn(),
    regroup: vi.fn().mockResolvedValue(false),
  };
  const ui = render(<Review {...handlers} w={w} d={w.decisions[0]} />);
  pickPeer();
  type(screen.getByLabelText(/调整理由/), "交接和自测一起核对");
  const newer = { ...w, revision: w.revision + 1 };
  newer.decisions[0] = { ...w.decisions[0], related_decision_id: "B" };
  ui.rerender(<Review {...handlers} w={newer} d={newer.decisions[0]} />);
  expect(screen.getByDisplayValue("交接和自测一起核对")).toBeTruthy();
  expect(button("合并为 1 条").disabled).toBe(true);
  fireEvent.click(button("我已重新核对"));
  expect(handlers.regroup).not.toHaveBeenCalled();
  fireEvent.click(button("合并为 1 条"));
  expect(handlers.regroup.mock.calls[0][0].groups[0].related_decision_id).toBe("B");
});
