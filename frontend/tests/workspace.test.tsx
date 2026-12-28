import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useWorkspace } from "../components/useWorkspace";
import { api, ApiError } from "../lib/api";
import { sample } from "./sample";

it("warns before leaving unexported manual work, then lifts the warning on export", async () => {
  const w = sample();
  w.decisions[0].state = "confirmed";
  w.can_export = true;
  w.counts.confirmed = 1;
  w.counts.pending = 0;
  vi.spyOn(api, "get").mockResolvedValue(w);
  const file = { content: "a", filename: "sample", media_type: "text/csv" };
  vi.spyOn(api, "export").mockResolvedValue({
    preview: { ...w, revision: 4, exported: { available: true, snapshot_revision: 4, exported_at: "now" } },
    files: { task_table: file, change_note: file },
  });
  const { result } = renderHook(() => useWorkspace());
  await waitFor(() => expect(result.current.w?.revision).toBe(3));
  const canLeave = () => window.dispatchEvent(new Event("beforeunload", { cancelable: true }));
  expect(canLeave()).toBe(false);
  await act(async () => {
    await result.current.generate();
  });
  expect(canLeave()).toBe(true);
});
beforeEach(() => {
  history.replaceState(null, "", "/?workspace=ws_ab1234567890");
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
});
afterEach(cleanup);

it("refreshes a stale revision before allowing another write and never resubmits on its own", async () => {
  const w = sample();
  vi.spyOn(api, "get")
    .mockResolvedValueOnce(w)
    .mockResolvedValue({ ...w, revision: 4 });
  const submit = vi
    .spyOn(api, "decide")
    .mockRejectedValueOnce(new ApiError("已过期", "REVISION_CONFLICT", 409))
    .mockResolvedValue({ preview: { ...w, revision: 5 } });
  const { result } = renderHook(() => useWorkspace());
  await waitFor(() => expect(result.current.w?.revision).toBe(3));
  await act(async () => {
    await result.current.submit("K7", { action: "confirm" });
  });
  expect(result.current.problem?.refresh).toBe(true);
  await act(async () => {
    await result.current.submit("K7", { action: "confirm" });
  });
  expect(submit).toHaveBeenCalledTimes(1);
  await act(async () => {
    await result.current.refresh();
  });
  expect(result.current.problem).toBeUndefined();
  expect(submit).toHaveBeenCalledTimes(1);
  await act(async () => {
    await result.current.submit("K7", { action: "confirm" });
  });
  expect(submit.mock.calls[1][0].revision).toBe(4);
});

it("aborts only the local wait, then restores the completed analysis without a second request", async () => {
  const w = sample();
  vi.spyOn(api, "get")
    .mockResolvedValueOnce({ ...w, analysis: null, decisions: [] })
    .mockResolvedValue({ ...w, revision: 4 });
  const analyze = vi.spyOn(api, "analyze").mockImplementation(
    (_, _ids, signal) =>
      new Promise((_, reject) => {
        signal.addEventListener("abort", () => reject(new ApiError("停止等待", "ABORT")));
      }),
  );
  const { result } = renderHook(() => useWorkspace());
  await waitFor(() => expect(result.current.w?.revision).toBe(3));
  await act(async () => {
    const first = result.current.analyze([]);
    await result.current.analyze([]);
    result.current.stop();
    await first;
  });
  expect(result.current.problem?.refresh).toBe(true);
  await act(async () => {
    await result.current.refresh();
  });
  expect(result.current.view).toBe("review");
  expect(analyze).toHaveBeenCalledTimes(1);
});

it("retains the loaded workspace if a replacement file fails", async () => {
  const w = { ...sample(), analysis: null };
  vi.spyOn(api, "get").mockResolvedValue(w);
  vi.spyOn(api, "importFiles").mockRejectedValue(new ApiError("第 2 行表头有误", "INVALID_CSV", 400));
  const { result } = renderHook(() => useWorkspace());
  await waitFor(() => expect(result.current.w?.revision).toBe(3));
  await act(async () => {
    await result.current.ingest("table", new File(["x"], "bad.csv"));
  });
  expect(result.current.w).toEqual(w);
  expect(result.current.problem?.message).toContain("第 2 行");
});

it("合并定位新编号，改挂使用服务端裁剪后的依据，不能覆盖更新的修订", async () => {
  const w = sample();
  const d = { ...w.decisions[0], id: "K11", related_decision_id: "K3", evidence_ids: ["A", "S1"] };
  w.decisions.push({ ...d, id: "K8" });
  const fresh = { ...w, revision: 4, decisions: [d] };
  const changed = {
    ...w,
    revision: 5,
    decisions: [{ ...d, evidence_ids: ["S1"], related_decision_id: "K4" }],
  };
  vi.spyOn(api, "get").mockResolvedValueOnce(w).mockResolvedValue(changed);
  const merge = vi.spyOn(api, "regroup").mockResolvedValue({
    preview: fresh,
    decision_ids: ["K11"],
    replaced_decision_ids: ["K7", "K8"],
  });
  const link = vi
    .spyOn(api, "relationship")
    .mockResolvedValueOnce({ preview: changed })
    .mockRejectedValueOnce(new ApiError("请刷新", "REVISION_CONFLICT", 409));
  const { result } = renderHook(() => useWorkspace());
  await waitFor(() => expect(result.current.w?.revision).toBe(3));
  const input = {
    decision_ids: ["K7", "K8"],
    groups: [{ changes: [{ field: "责任人", evidence_ids: ["S1"] }], related_decision_id: "K3" }],
  };
  await act(async () => {
    const first = result.current.regroup(input);
    await result.current.regroup(input);
    await first;
  });
  expect(merge).toHaveBeenCalledTimes(1);
  expect(result.current.active?.id).toBe("K11");
  expect(new URLSearchParams(location.search).get("decision")).toBe("K11");
  await act(async () => {
    await result.current.relationship("K11", "K4");
  });
  expect(link.mock.calls[0][0].revision).toBe(4);
  expect(result.current.active?.evidence_ids).toEqual(["S1"]);
  await act(async () => {
    await result.current.relationship("K11", null);
  });
  expect(result.current.problem?.refresh).toBe(true);
  expect(result.current.active?.related_decision_id).toBe("K4");
  await act(async () => {
    await result.current.relationship("K11", null);
    await result.current.refresh();
  });
  expect(link).toHaveBeenCalledTimes(2);
});
