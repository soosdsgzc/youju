import { readFileSync } from "node:fs";
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { Summary } from "../components/Summary";
import { useWorkspace } from "../components/useWorkspace";
import Example from "../app/example/page";
import analysis from "../app/example/analysis.json";
import { api, preview } from "../lib/api";
import { excerpt, findings, reportText } from "../lib/assistant";
import { summaryOf } from "../lib/review";
import { sample } from "./sample";

const button = (name: string | RegExp) => screen.getByRole("button", { name });
const realSample = () => preview.parse({ ...sample(), ...analysis, evidence_keys: {} });

beforeEach(() => {
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("只读示例的引用逐字来自公开的聊天 CSV，任务值一致，不含其他批次或用户工作区", () => {
  const read = (file: string) =>
    readFileSync("public/examples/" + file + ".csv", "utf8")
      .trim()
      .split(/\r?\n/)
      .slice(1);
  expect(analysis.chats.map((m) => Object.values(m).join(","))).toEqual(read("chat"));
  expect(analysis.tasks.map((m) => Object.values(m).join(","))).toEqual(read("tasks"));
  const ids = analysis.chats.map((m) => m.编号);
  for (const f of Object.values(findings(realSample())).flat()) {
    expect(f.evidence.length).toBeGreaterThan(0);
    expect(f.evidence.every((id) => ids.includes(id))).toBe(true);
  }
  expect(analysis).not.toHaveProperty("workspace_id");
  expect(analysis.analysis).not.toHaveProperty("request_ids");
});

it("查看示例、问题与完整原话均不发请求、不创建工作区、不提供写入操作", () => {
  const request = vi.fn();
  vi.stubGlobal("fetch", request);
  const last = localStorage.getItem("youju:last");
  render(<Example />);
  fireEvent.click(button("有哪些风险？"));
  fireEvent.click(button(/为什么这样判断/));
  const dialog = within(screen.getByRole("dialog"));
  for (const id of ["B-02", "B-03"]) {
    const record = analysis.chats.find((m) => m.编号 === id)!;
    expect(dialog.getByText(record.内容)).toBeTruthy();
  }
  fireEvent.click(button("返回解读"));
  fireEvent.click(button("谁要跟进？"));
  expect(screen.queryByText("去跟进")).toBeNull();
  expect(screen.queryByText("去核对")).toBeNull();
  expect(localStorage.getItem("youju:last")).toBe(last);
  expect(request).not.toHaveBeenCalled();
});

it("显示本批风险和下一步，引用预览保留限定词，跳到具体建议", () => {
  const w = realSample();
  w.risks.unshift({ ...w.risks[0], id: "old", summary: "旧承诺", origin: "history" });
  const go = vi.fn();
  render(<Summary w={w} go={go} />);
  expect(screen.queryByText("旧承诺")).toBeNull();
  expect(screen.getByText("销售向客户乙纠正之前的时间承诺")).toBeTruthy();
  const source = within(button("展开引用的完整原话"));
  expect(source.getByText(/目前还是希望 18 日上线，我昨晚已经跟他们说应该能赶上/)).toBeTruthy();
  expect(source.getByText(/本期依然不做/)).toBeTruthy();
  fireEvent.click(screen.getAllByRole("button", { name: "去核对" })[1]);
  expect(go).toHaveBeenCalledWith("review", "W-01", "K2");
});

it("原句匹配不拼接不同句子或把否定改成肯定，无匹配回退到原话", () => {
  const risk = findings(realSample()).risks[0];
  const text = "我还在等答复。没有承诺 18 日能上线。需要继续等。";
  expect(excerpt(text, risk)).toBe("没有承诺 18 日能上线。");
  expect(excerpt("无关的第一句。无关的下一句。", risk)).toBe("无关的第一句。无关的下一句。");
});

it("跟进人筛选只列出未结项，可进入特定动作", () => {
  const w = realSample();
  w.actions.push({ ...w.actions[0], id: "F90", summary: "旧动作已结", state: "closed" });
  const go = vi.fn();
  render(<Summary w={w} go={go} />);
  fireEvent.click(button("谁要跟进？"));
  fireEvent.click(button("客服 1"));
  expect(screen.queryByText("旧动作已结")).toBeNull();
  expect(screen.getByText(w.actions[1].summary)).toBeTruthy();
  fireEvent.click(button("去跟进"));
  expect(go).toHaveBeenCalledWith("items", "W-01", w.actions[1].id);
  fireEvent.click(button("未指定 2"));
  expect(screen.queryByText(w.actions[1].summary)).toBeNull();
  expect(screen.getByText(w.items[0].questions![0])).toBeTruthy();
});

it("没有改表建议时优先呈现待办，说明保留原值的依据", () => {
  const w = realSample();
  w.risks = [];
  w.decisions = [];
  w.ai_summary = undefined;
  render(<Summary w={w} go={vi.fn()} />);
  expect(screen.getByRole("heading", { level: 2, name: w.actions[0].summary })).toBeTruthy();
  fireEvent.click(button("为什么没改？"));
  expect(screen.getByText("据项目负责人的消息，W-02 本期依然不做，后续排期另议")).toBeTruthy();
  fireEvent.click(button(/查看依据\s*1 条/));
  expect(within(screen.getByRole("dialog")).getByText("B-03")).toBeTruthy();
});

it("保留经版本区分的原话，缺失原话时不冒用同编号的新版", () => {
  const w = sample();
  w.evidence_keys.S1 = "S1@new";
  w.decisions[0].evidence_ids = ["S1@old"];
  render(<Summary w={w} go={vi.fn()} />);
  fireEvent.click(button(/为什么这样判断/));
  const proof = within(screen.getByRole("dialog"));
  expect(proof.getByText(/仅存摘要/)).toBeTruthy();
  expect(proof.queryByText(w.chats[0].内容)).toBeNull();
});

it("汇报严格区分最终写入和建议，旧事项只计数，修改前的建议与历史原话不进入汇报", () => {
  const w = realSample();
  const d = w.decisions[0];
  d.state = "modified";
  d.changes[0].after = "新的负责人";
  d.changes[1].after = "下周一";
  w.decisions[1].state = "rejected";
  w.decisions[1].reason = "仍需核实";
  w.actions.push({ ...w.actions[0], id: "F99", origin: "history", summary: "上周的旧事" });
  const report = reportText(w, findings(w));
  expect(report).toContain("已确认写入");
  expect(report).toContain("责任人 新的负责人，截止日 下周一");
  expect(report).not.toContain("9 月 19 日");
  expect(report).toContain("待确认 · 尚未写入");
  expect(report).toContain("仍需核实");
  expect(report).not.toContain(d.changes[0].proposed);
  expect(report).toContain("1 项此前未结");
  expect(report).not.toContain("上周的旧事");
  expect(report).not.toContain(w.chats[0].内容);
});

it("复制汇报只在点击时执行，失败时保留全文供手动复制", async () => {
  const writeText = vi.fn().mockRejectedValueOnce(new Error("blocked")).mockResolvedValue(undefined);
  vi.stubGlobal("navigator", { clipboard: { writeText } });
  render(<Summary w={realSample()} />);
  fireEvent.click(button("整理进展汇报"));
  expect(writeText).not.toHaveBeenCalled();
  fireEvent.click(button("复制汇报"));
  expect(await screen.findByText(/手动复制/)).toBeTruthy();
  fireEvent.click(button("复制汇报"));
  expect(await screen.findByText("已复制到剪贴板。")).toBeTruthy();
  expect(writeText.mock.calls[1][0]).toContain("项目进展汇报（示例）");
});

it("跳过模型的空批不虚构风险、待办或模型调用", () => {
  const w = sample();
  w.decisions = [];
  w.analysis = { status: "skipped", calls: 0 };
  render(<Summary w={w} go={vi.fn()} />);
  expect(screen.getByText("沿用已有核对记录，本批未调用模型")).toBeTruthy();
  expect(screen.getByText("本批没有改表建议或待跟进事项。")).toBeTruthy();
  fireEvent.click(button("有哪些风险？"));
  expect(screen.getByText("本批分析没有列出新的风险提醒。")).toBeTruthy();
});

it("有摘要时分析完成默认落在助理，可刷新定位，显式书签仍直达核对", async () => {
  const w = sample();
  w.ai_summary = summaryOf(w);
  history.replaceState(null, "", "/?workspace=" + w.workspace_id);
  vi.spyOn(api, "get")
    .mockResolvedValueOnce({ ...w, analysis: null, decisions: [] })
    .mockResolvedValue(w);
  const call = vi.spyOn(api, "analyze").mockResolvedValue({ preview: w });
  const { result, unmount } = renderHook(() => useWorkspace());
  await waitFor(() => expect(result.current.w).toBeTruthy());
  await act(async () => {
    await result.current.analyze([]);
  });
  expect(result.current.view).toBe("brief");
  expect(location.search).toContain("view=brief");
  await act(async () => {
    await result.current.refresh();
  });
  expect(result.current.view).toBe("brief");
  act(() => result.current.go("review", "T-3", "K7"));
  unmount();
  const next = renderHook(() => useWorkspace());
  await waitFor(() => expect(next.result.current.view).toBe("review"));
  expect(next.result.current.active?.id).toBe("K7");
  expect(call).toHaveBeenCalledTimes(1);
});

it("风险只跳到同任务、同版依据且唯一的本批未结动作", () => {
  const w = realSample();
  const go = vi.fn();
  const view = render(<Summary w={w} go={go} />);
  fireEvent.click(button("查看相关跟进"));
  expect(go).toHaveBeenCalledWith("items", "W-02", "F5");
  const a = w.actions[0];
  for (const other of [
    { ...a, evidence_ids: ["B-03@new"] },
    { ...a, task_id: "W-01" },
    { ...a, origin: "history" as const },
    { ...a, state: "closed" as const },
  ]) {
    view.rerender(<Summary w={{ ...w, actions: [other] }} go={go} />);
    expect(button("查看风险")).toBeTruthy();
  }
  view.rerender(<Summary w={{ ...w, actions: [a, { ...a, id: "F9" }] }} go={go} />);
  fireEvent.click(button("查看风险"));
  expect(go).toHaveBeenLastCalledWith("risks", "W-02", w.risks[0].id);
});

it("助理列表直接对照每一条建议，长进展不会整行消失或连带隐藏其他字段", () => {
  const w = realSample();
  const handoff = w.decisions[0];
  handoff.changes.push({ ...w.decisions[1].changes[0] });
  const go = vi.fn();
  const { container } = render(<Summary w={w} go={go} />);
  const cards = [...container.querySelectorAll<HTMLElement>(".more-findings article")];
  expect(cards).toHaveLength(w.decisions.length);
  for (const [index, card] of cards.entries()) {
    const changes = w.decisions[index].changes;
    const rows = card.querySelectorAll(".proposals > div");
    expect(rows).toHaveLength(changes.length);
    rows.forEach((row, i) => {
      expect(row.querySelector("dt")?.textContent).toBe(changes[i].field);
      expect(row.querySelector("dd span")?.textContent).toBe(changes[i].before);
      expect(row.querySelector("dd strong")?.textContent).toBe(changes[i].proposed);
    });
  }
  expect(go).not.toHaveBeenCalled();
  fireEvent.click(within(cards[1]).getByRole("button", { name: "去核对" }));
  expect(go).toHaveBeenCalledWith("review", "W-01", "K2");
});

it("长进展和标题完全一致时只读一遍，原建议、完整依据和汇报保持不变", () => {
  const w = realSample();
  const d = w.decisions[1];
  const text = "全部导出自测通过，仍待客服完成客户样本核对，结果出来之后再决定是否交付";
  d.changes[0].proposed = text;
  d.summary = text + "。";
  const original = reportText(w, findings(w));
  const { container } = render(<Summary w={w} />);
  const card = container.querySelectorAll<HTMLElement>(".more-findings article")[1];
  expect(card.querySelector("h3")?.textContent).toBe("开发进展");
  expect(card.querySelector("dd strong")?.textContent).toBe(text);
  expect(card.textContent?.split(text)).toHaveLength(2);
  fireEvent.click(within(card).getByRole("button", { name: /为什么这样判断/ }));
  const dialog = screen.getByRole("dialog");
  expect(dialog.querySelector("dd strong")?.textContent).toBe(text);
  expect(dialog.textContent).toContain("B-05");
  expect(d.summary).toBe(text + "。");
  expect(reportText(w, findings(w))).toBe(original);
});
