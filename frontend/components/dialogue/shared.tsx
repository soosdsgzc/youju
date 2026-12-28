import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { Check, Copy, X } from "lucide-react";
import type { Workspace } from "../../lib/api";
import type { useWorkspace } from "../useWorkspace";
import { quote, batchName } from "../../lib/review";
import css from "./conversation.module.css";

export type Session = ReturnType<typeof useWorkspace>;
export type Panel =
  | "history"
  | "record"
  | "materials"
  | "table"
  | "chat"
  | "changes"
  | "risks"
  | "report"
  | "tools"
  | "upload"
  | "evidence";
export type Show = (panel: Panel, ids?: string[]) => void;
export type Open = { w: Workspace; show: Show };
export const ui = (...tokens: (string | false | null | undefined)[]) =>
  tokens
    .filter(Boolean)
    .join(" ")
    .split(/\s+/)
    .map((x) => css[x])
    .filter(Boolean)
    .join(" ");

export function AI() {
  return (
    <span className={ui("ai")}>
      <span className={ui("sound")} aria-hidden="true">
        <i />
        <i />
        <i />
        <i />
        <i />
      </span>
      有据 AI
    </span>
  );
}

export function Box({
  title,
  close,
  children,
  wide = false,
  footer,
}: {
  title: string;
  close: () => void;
  children: ReactNode;
  wide?: boolean;
  footer?: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const label = useId();
  useEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return (
    <dialog
      className={ui("overlay", wide && "wide-box")}
      ref={ref}
      aria-labelledby={label}
      onCancel={(e) => {
        e.preventDefault();
        close();
      }}
      onClick={(e) => {
        if (e.target !== ref.current) return;
        const r = ref.current.getBoundingClientRect();
        if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) close();
      }}
    >
      <div className={ui("dialog-top")}>
        <h2 id={label}>{title}</h2>
        <div className={ui("fill")} />
        <button className={ui("icon")} onClick={close} aria-label="关闭">
          <X size={18} />
        </button>
      </div>
      <div className={ui("dialog-body")}>{children}</div>
      {footer}
    </dialog>
  );
}

export function CopyText({ text, children }: { text: string; children: ReactNode }) {
  const [status, setStatus] = useState<"done" | "manual">();
  const area = useRef<HTMLTextAreaElement>(null);
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setStatus("done");
    } catch {
      setStatus("manual");
    }
  }
  useEffect(() => {
    if (status === "manual") area.current?.select();
    if (status !== "done") return;
    const timer = setTimeout(() => setStatus(undefined), 1800);
    return () => clearTimeout(timer);
  }, [status]);
  return (
    <>
      <button className={ui("secondary sm")} onClick={copy}>
        {status === "done" ? (
          <>
            <Check size={14} />
            已复制
          </>
        ) : (
          <>
            <Copy size={14} />
            {children}
          </>
        )}
      </button>
      {status === "manual" && (
        <div className={ui("manual-copy")}>
          <small>浏览器未允许复制。可选中下方内容手动复制。</small>
          <textarea ref={area} aria-label="手动复制草稿" readOnly value={text} />
        </div>
      )}
    </>
  );
}

export function Highlight({ text, terms = [] }: { text: string; terms?: string[] }) {
  const lower = text.toLowerCase();
  const words = Array.from(
    new Set(terms.filter((t) => t.trim() && t.length <= 60 && lower.includes(t.toLowerCase()))),
  )
    .sort((a, b) => b.length - a.length)
    .slice(0, 12);
  if (!words.length) return text;
  const matcher = new RegExp(
    "(" + words.map((v) => v.replace(/[.*+?^$(){}|[\]\\]/g, "\\$&")).join("|") + ")",
    "gi",
  );
  return text.split(matcher).map((s, i) => (i % 2 ? <mark key={i}>{s}</mark> : s));
}

export function Sources({ w, ids, terms = [] }: { w: Workspace; ids: string[]; terms?: string[] }) {
  return (
    <>
      {ids.map((id, index) => {
        const q = quote(w, id);
        return (
          <article className={ui("quote")} key={id}>
            <div className={ui("who")}>
              {ids.length > 1 && <b className={ui("cite ref-number")}>{index + 1}</b>}
              <strong>
                <Highlight text={q.source} terms={terms} />
              </strong>
              <time>
                <Highlight text={q.time} terms={terms} />
              </time>
              {q.batch && q.batch !== w.batch_id && <small>{batchName(q.batch)}</small>}
              <code>
                <Highlight text={q.id} terms={terms} />
              </code>
            </div>
            <p>
              <Highlight text={q.content} terms={terms} />
            </p>
          </article>
        );
      })}
    </>
  );
}

export function Cite({ w, id, n, show }: Open & { id: string; n: number }) {
  const q = quote(w, id);
  return (
    <button
      className={ui("cite")}
      onClick={() => show("evidence", [id])}
      aria-label={"查看" + q.source + "原话 " + id}
      title={"查看 " + id + " 原话"}
    >
      {n}
    </button>
  );
}
