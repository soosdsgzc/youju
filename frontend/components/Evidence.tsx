import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { ArrowRight, ArrowUpRight, Calendar, ClipboardCheck, ListTodo, UserRound } from "lucide-react";
import type { Decision, Workspace } from "../lib/api";
import { highlights, quote, recordKey, value, type Highlight } from "../lib/review";
import { Modal, QuoteHeader } from "./Common";

function highlighted(content: string, parts: Highlight[], focus: number | null) {
  const nodes: ReactNode[] = [];
  let from = 0;
  for (const { start, end, index } of parts) {
    nodes.push(content.slice(from, start));
    nodes.push(
      <mark key={index} className={focus !== null && focus !== index ? "dim" : ""} data-match={index}>
        {content.slice(start, end)}
      </mark>,
    );
    from = end;
  }
  nodes.push(content.slice(from));
  return nodes;
}

// A line must reach its own mark without running through the speaker, time or controls.
function useLinks(focus: number | null, decision: Decision) {
  const root = useRef<HTMLDivElement>(null);
  const svg = useRef<SVGSVGElement>(null);
  useLayoutEffect(() => {
    const box = root.current;
    const layer = svg.current;
    const meta = box?.querySelector<HTMLElement>(".quote-meta");
    const body = box?.querySelector<HTMLElement>(".quote p");
    if (!box || !layer || !meta || !body) return;

    const measure = () => {
      layer.replaceChildren();
      if (box.clientWidth < 600 || !layer.getClientRects().length) return;
      const rect = box.getBoundingClientRect();
      const header = meta.getBoundingClientRect();
      const paragraph = body.getBoundingClientRect();
      const lineHeight = parseFloat(getComputedStyle(body).lineHeight);
      const obstacles = Array.from(meta.children, (node) => node.getBoundingClientRect());
      const pairs = Array.from(box.querySelectorAll<HTMLElement>("[data-start]")).flatMap((start) => {
        const key = start.dataset.start;
        if (focus !== null && Number(key) !== focus) return [];
        const end = box.querySelector<HTMLElement>('[data-match="' + key + '"]');
        if (!end || end.getClientRects().length !== 1 || start.getClientRects().length !== 1) return [];
        const a = start.getBoundingClientRect();
        const b = end.getBoundingClientRect();
        // A mark on a later line has other text above it. Keep it highlighted without a path.
        if (b.top + b.height / 2 >= paragraph.top + lineHeight || header.top - a.bottom < 32) return [];
        const center = b.left + b.width / 2;
        // Prefer the centre, allowing a small adjustment within the highlighted text.
        const candidates = [center, ...obstacles.flatMap((r) => [r.left - 8, r.right + 8])];
        const target = candidates
          .filter(
            (u) =>
              u >= b.left + 4 &&
              u <= b.right - 4 &&
              !obstacles.some((r) => u > r.left - 8 && u < r.right + 8),
          )
          .sort((u, v) => Math.abs(u - center) - Math.abs(v - center))[0];
        if (target === undefined) return [];
        return [
          {
            x: a.left + a.width / 2 - rect.left,
            y: a.bottom - rect.top,
            u: target - rect.left,
            v: b.top - rect.top - 4,
          },
        ];
      });
      if (pairs.length === 2 && pairs[0].u >= pairs[1].u - 12) return;

      const bend = header.top - rect.top - 2;
      for (const { x, y, u, v } of pairs) {
        const handle = (bend - y) * 0.62;
        const path = document.createElementNS(layer.namespaceURI, "path");
        path.setAttribute(
          "d",
          `M ${x} ${y} C ${x} ${y + handle} ${u} ${bend - handle} ${u} ${bend} L ${u} ${v}`,
        );
        layer.append(path);
        for (const [cx, cy] of [
          [x, y],
          [u, v],
        ]) {
          const dot = document.createElementNS(layer.namespaceURI, "circle");
          dot.setAttribute("cx", String(cx));
          dot.setAttribute("cy", String(cy));
          dot.setAttribute("r", "3.25");
          layer.append(dot);
        }
      }
    };
    const observer = new ResizeObserver(measure);
    observer.observe(box);
    observer.observe(meta);
    observer.observe(body);
    document.fonts?.addEventListener?.("loadingdone", measure);
    measure();
    return () => {
      observer.disconnect();
      document.fonts?.removeEventListener?.("loadingdone", measure);
    };
  }, [focus, decision]);
  return { root, svg };
}

export function Evidence({ w, d }: { w: Workspace; d: Decision }) {
  const [focus, setFocus] = useState<number | null>(null);
  const [context, setContext] = useState<string>();
  const { root, svg } = useLinks(focus, d);
  const quotes = d.evidence_ids.map((id) => quote(w, id));
  const refs = focus === null ? d.evidence_ids : (d.changes[focus].evidence_ids ?? d.evidence_ids);
  const short =
    d.changes.length <= 2 && d.changes.every((c) => Math.max(c.before.length, value(d, c).length) <= 12);
  const linkable = quotes.length === 1 && short;
  const loc = w.chats.findIndex((c) => recordKey(w, c.编号) === context);
  const neighbors =
    loc === -1 ? [] : w.chats.slice(Math.max(0, loc - 2), loc + 3).map((c) => recordKey(w, c.编号));
  const related = w.decisions.filter((o) => o.task_id === d.task_id).flatMap((o) => o.evidence_ids);
  const visible = Array.from(new Set([...neighbors, ...related]));
  return (
    <div className="evidence" ref={root}>
      <div className={"differences " + (short ? "short" : "long")}>
        {d.changes.map((c, index) => {
          const Icon =
            c.field === "责任人"
              ? UserRound
              : c.field === "截止日"
                ? Calendar
                : c.field === "验收条件"
                  ? ClipboardCheck
                  : ListTodo;
          return (
            <button
              key={c.field}
              className="diff"
              aria-label={c.field + "，从" + (c.before || "未填写") + "改为" + (value(d, c) || "未填写")}
              aria-pressed={focus === index}
              onClick={() => setFocus(focus === index ? null : index)}
            >
              <span className="field">
                <Icon />
                {c.field}
              </span>
              <span className="values">
                <span className="old">{c.before || "未填写"}</span>
                <ArrowRight />
                <span className="new">
                  <span data-start={index}>{value(d, c) || "未填写"}</span>
                </span>
              </span>
            </button>
          );
        })}
      </div>
      {quotes.map((q) => (
        <div className={"quote " + (!refs.includes(q.id) ? "unfocused" : "")} key={q.id}>
          <QuoteHeader q={q}>
            <button className="link context" aria-label="查看上下文" onClick={() => setContext(q.id)}>
              <span>查看上下文</span>
              <ArrowUpRight />
            </button>
          </QuoteHeader>
          <p>{highlighted(q.content, highlights(d, quotes, q), focus)}</p>
        </div>
      ))}
      {!quotes.length && <p className="notes">未找到可引用的原话，请核对来源。</p>}
      {linkable && <svg aria-hidden="true" className="links" ref={svg} />}
      {context && (
        <Modal title="原话与上下文" onClose={() => setContext(undefined)}>
          <div className="dialog-body">
            <p className="muted">所选原话、前后各两条聊天及这项任务的其他依据</p>
            {visible.map((id) => {
              const q = quote(w, id);
              return (
                <div key={id} className={"quote " + (context === id ? "chosen" : "")}>
                  <QuoteHeader q={q} />
                  <p>{q.content}</p>
                </div>
              );
            })}
          </div>
        </Modal>
      )}
    </div>
  );
}
