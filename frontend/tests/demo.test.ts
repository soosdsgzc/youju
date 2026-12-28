import { expect, it } from "vitest";
import { decide, example, files, query } from "../demo/engine";
import { original } from "../lib/review";
import type { Operation } from "../lib/api";

it("uses the 4 tasks and 6 public quotes without a model call", () => {
  const w = example();
  expect([
    w.tasks.length,
    w.chats.length,
    w.counts.pending,
    w.risks.length,
    w.analysis?.calls,
  ]).toEqual([4, 6, 3, 1, 0]);
  expect(w.risks[0].evidence_ids).toEqual(["B-02", "B-03"]);
  expect(() => files(w)).toThrow("先处理");
});
it("never rewrites the task about the conflicting customer promise", () => {
  let w = example();
  const promise = w.tasks[1];
  for (const d of w.decisions) w = decide(w, d.id, { action: "confirm" });
  expect(w.tasks[1]).toEqual(promise);
  expect(files(w).csv).toContain("核对记录");
  expect(files(w).note).toContain("B-02");
  expect(query(w, "W-02，帮我回复客户").draft).toContain("排期确认后");
});
it("undo only reverts the selected change, including on a shared row", () => {
  const a = example();
  const b = decide(a, "K1", { action: "confirm" });
  const c = decide(b, "K2", { action: "confirm" });
  const d = decide(c, "K1", { action: "undo" });
  expect(a.tasks[0].责任人).toBe("林川");
  expect(c.tasks[0].责任人).toBe("周宁");
  expect(d.tasks[0].责任人).toBe("林川");
  expect(d.tasks[0].当前安排).toBe(c.tasks[0].当前安排);
  expect(original(d)).toEqual(a.tasks);
  expect(() => decide(c, "K1", { action: "confirm" })).toThrow();
});
it("rejects unsubstantiated acceptance and formula-like cell values", () => {
  for (const value of ["已验收", "=5+1", "-3", "@test", "    +12"]) {
    expect(() =>
      decide(example(), "K2", {
        action: "modify",
        reason: "测试",
        changes: { 当前安排: value },
      }),
    ).toThrow();
  }
});
it("retains the reason and the original value when deferring or rejecting", () => {
  for (const action of ["defer", "reject"] as const) {
    const w = example();
    expect(() => decide(w, "K1", { action })).toThrow();
    const s = decide(w, "K1", { action, reason: "等客户确认" });
    expect(s.tasks).toEqual(w.tasks);
    expect(s.decisions[0].reason).toBe("等客户确认");
  }
});
it("uses the edited assignment on follow-up and only answers about this sample", () => {
  const s = decide(example(), "K1", {
    action: "modify",
    reason: "协商后延期",
    changes: { 责任人: "周宁", 截止日: "9 月 21 日" },
  });
  expect(query(s, "W-01 交付日期").lines[0].text).toContain("21 日");
  expect(query(s, "为什么？", "W-01").focus_id).toBe("W-01");
  expect(query(s, "今天吃什么").kind).toBe("help");
});
it("allows export for every completed review path and locks it again on undo", () => {
  const options: Operation["action"][] = [
    "confirm",
    "modify",
    "reject",
    "defer",
  ];
  for (const a of options)
    for (const b of options)
      for (const c of options) {
        let w = example();
        [a, b, c].forEach((action, i) => {
          const d = w.decisions[i];
          w = decide(w, d.id, {
            action,
            reason: "核对示例",
            changes:
              action === "modify"
                ? Object.fromEntries(
                    d.changes.map((c) => [c.field, c.proposed + "（调整）"]),
                  )
                : undefined,
          });
          expect(w.can_export).toBe(i === 2);
        });
        expect(files(w).csv.split("\r\n")).toHaveLength(6);
        expect(() => files(decide(w, "K3", { action: "undo" }))).toThrow();
      }
});
