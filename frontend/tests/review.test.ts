import { describe, expect, it, vi, afterEach } from "vitest";
import { api, preview, validateFile } from "../lib/api";
import {
  acceptance,
  headline,
  highlights,
  label,
  leadApproves,
  original,
  quote,
  recordKey,
} from "../lib/review";
import { handoff, sample } from "./sample";

describe("evidence", () => {
  it("connects two exact phrases in the same message", () => {
    const q = quote(sample(), "S1");
    expect(highlights(handoff, [q], q).map((h) => q.content.slice(h.start, h.end))).toEqual([
      "林可接手",
      "截止日调整到 10 日",
    ]);
    expect(headline(handoff)).toBe("林可接手，交付顺延一天");
  });
  it("omits ambiguous names and dates in a different month", () => {
    const q = { ...quote(sample(), "S1"), content: "林可找林可，交付日调整到 5 月 10 日。" };
    expect(highlights(handoff, [q], q)).toEqual([]);
  });
  it("matches corrected records by full key and never fills old evidence from a correction", () => {
    const w = sample();
    w.history.quotes.S1 = { content: "旧原话", source: "甲", time: "昨日" };
    w.evidence_keys.S1 = "S1@1a2b";
    expect(recordKey(w, "S1")).toBe("S1@1a2b");
    expect(quote(w, "S1").content).toBe("旧原话");
    expect(quote(w, "S1@1a2b").content).toBe(w.chats[0].内容);
    w.history.quotes = {};
    expect(quote(w, "S1").missing).toBe(true);
  });
  it("separates changed text even before analysis", () => {
    const w = sample();
    w.evidence_keys = {};
    w.changed_records = [
      { id: "S1", old_quote: null, new_record: w.chats[0], evidence_key: "S1@latest", old_decision_summaries: [] },
    ];
    expect(quote(w, "S1").missing).toBe(true);
    expect(quote(w, "S1@latest").content).toBe(w.chats[0].内容);
  });
  it("rebuilds the import view without mutating preview values", () => {
    const w = sample();
    w.tasks[0].责任人 = "林可";
    w.decisions[0].state = "confirmed";
    expect(original(w)[0].责任人).toBe("甲");
    expect(w.tasks[0].责任人).toBe("林可");
  });
  it("does not call unscheduled work development progress", () => {
    const change = { ...handoff.changes[0], field: "当前安排", proposed: "客户需求未排开发" };
    expect(label({ ...handoff, changes: [change] })).toBe("需求进展");
  });
  it("requires independent confirmation for edited acceptance and checks source and negation", () => {
    expect(acceptance(handoff, { 责任人: "已验收" })).toBe(true);
    const q = { ...quote(sample(), "S1"), content: "我确认验收通过" };
    expect(leadApproves(q)).toBe(true);
    expect(leadApproves({ ...q, source: "客服核查" })).toBe(false);
    expect(leadApproves({ ...q, content: "不同意，不能验收通过" })).toBe(false);
  });
});

describe("API contract", () => {
  afterEach(() => vi.unstubAllGlobals());
  it("rejects malformed and oversized files", () => {
    expect(() => validateFile(new File([""], "空.csv"))).toThrow("空");
    expect(() => validateFile(new File(["a"], "a.exe"))).toThrow("CSV");
    expect(() => validateFile(new File([new Uint8Array(5242881)], "a.csv"))).toThrow("5 MB");
  });
  it("rejects an invalid preview for a successful response", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json({ preview: {} })));
    await expect(api.get("ws_ab1234567890")).rejects.toMatchObject({ code: "FORMAT" });
    expect(preview.safeParse({ ...sample(), decisions: [{ ...handoff, state: "wrong" }] }).success).toBe(
      false,
    );
  });
  it("sends revisions once, surfacing conflicts without retrying", async () => {
    const fetcher = vi
      .fn()
      .mockResolvedValue(
        Response.json({ error: { code: "REVISION_CONFLICT", message: "版本冲突" } }, { status: 409 }),
      );
    vi.stubGlobal("fetch", fetcher);
    await expect(api.decide(sample(), "K7", { action: "confirm" })).rejects.toMatchObject({
      status: 409,
      code: "REVISION_CONFLICT",
    });
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect(JSON.parse(fetcher.mock.calls[0][1].body)).toEqual({
      workspace_id: "ws_ab1234567890",
      revision: 3,
      decision_id: "K7",
      action: "confirm",
    });
  });
  it("sends exactly the approved corrections", async () => {
    const fetcher = vi.fn().mockResolvedValue(Response.json({ preview: sample() }));
    vi.stubGlobal("fetch", fetcher);
    await api.analyze(sample(), ["S1"], new AbortController().signal);
    expect(JSON.parse(fetcher.mock.calls[0][1].body).confirm_corrections).toEqual(["S1"]);
  });
});
