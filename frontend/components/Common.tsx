import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { ChevronLeft, ChevronRight, X } from "lucide-react";
import { columns, type Task, type Workspace } from "../lib/api";
import { batchName, current, isWritten, quote, type Quote } from "../lib/review";

export function Modal({
  title,
  onClose,
  children,
  wide = false,
  blocked = false,
  drawer = false,
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
  wide?: boolean;
  blocked?: boolean;
  drawer?: boolean;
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
      ref={ref}
      className={drawer ? "drawer" : wide ? "wide" : ""}
      aria-labelledby={label}
      onCancel={(event) => {
        event.preventDefault();
        if (!blocked) onClose();
      }}
    >
      <div className="dialog-head">
        <h2 id={label}>{title}</h2>
        <button className="icon" aria-label="关闭" disabled={blocked} onClick={onClose}>
          <X />
        </button>
      </div>
      {children}
    </dialog>
  );
}

export function Paper({ kind }: { kind: "table" | "chat" | "note" }) {
  const table = kind === "table";
  return (
    <svg className="paper" aria-hidden="true" width="54" height="66" viewBox="0 0 54 66">
      <path d="M8 2H36L51 17V59Q51 63 47 63H8Q3 63 3 58V7Q3 2 8 2Z" fill="white" stroke="#d9d3cd" />
      <path d="M36 2V13Q36 17 40 17H51" stroke="#d9d3cd" fill="#f5f3ef" />
      {table ? (
        Array.from({ length: 12 }, (_, i) => (
          <rect
            key={i}
            x={12 + (i % 4) * 8}
            y={24 + Math.floor(i / 4) * 7}
            width="6"
            height="5"
            rx="1.1"
            fill={i < 4 ? "#28785b" : "#dfede5"}
          />
        ))
      ) : (
        <>
          <rect x="12" y="23" height="7" width="24" rx="3.5" fill="#f5ac80" />
          <rect x="18" y="33" height="7" width="23" rx="3.5" fill="#fbe1d2" />
        </>
      )}
      <text
        x="27"
        y="55"
        textAnchor="middle"
        fontSize="9"
        fontWeight="600"
        fill={table ? "#25765b" : "#b94c25"}
      >
        {kind === "note" ? "MD" : "CSV"}
      </text>
    </svg>
  );
}

export function Heading({
  eyebrow,
  title,
  sub,
  tools,
}: {
  eyebrow: ReactNode;
  title: string;
  sub?: ReactNode;
  tools?: ReactNode;
}) {
  return (
    <div className="intro">
      <div className="eyebrow-bar">
        <div className="eyebrow">{eyebrow}</div>
        {tools}
      </div>
      <h1>{title}</h1>
      {sub && <div className="subtitle">{sub}</div>}
    </div>
  );
}

export function Table({ rows, w }: { rows: Task[]; w?: Workspace }) {
  const updates = new Set(
    w
      ? current(w)
          .filter(isWritten)
          .flatMap((d) => d.changes.filter((c) => c.after !== c.before).map((c) => d.task_id + ":" + c.field))
      : [],
  );
  return (
    <div className="sheet" tabIndex={0} aria-label="工作清单">
      <table>
        <thead>
          <tr>
            {columns.map((k) => (
              <th key={k}>{k}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.编号}>
              {columns.map((k) => (
                <td key={k} data-title={k} className={updates.has(row.编号 + ":" + k) ? "applied" : ""}>
                  {row[k] || "—"}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function QuoteHeader({ q, children }: { q: Quote; children?: ReactNode }) {
  return (
    <div className="quote-meta">
      <code title={q.id}>{q.id.replace(/@[a-f0-9]{12}$/, " · 更正")}</code>
      <strong>{q.source}</strong>
      <span>{q.time}</span>
      {!q.missing && <span className="quote-batch">{batchName(q.batch)}</span>}
      {children}
    </div>
  );
}

export function Quotes({ w, ids }: { w: Workspace; ids: string[] }) {
  return (
    <>
      {Array.from(new Set(ids)).map((id) => {
        const q = quote(w, id);
        return (
          <div className="quote" key={id}>
            <QuoteHeader q={q} />
            <p>{q.content}</p>
          </div>
        );
      })}
    </>
  );
}

export function Pages({
  children,
  size = 20,
  startAt = 0,
}: {
  children: ReactNode[];
  size?: number;
  startAt?: number;
}) {
  const [requested, setPage] = useState(Math.max(0, Math.floor(startAt / size)));
  const max = Math.ceil(children.length / size);
  const page = Math.max(0, Math.min(requested, max - 1));
  const start = useRef<HTMLSpanElement>(null);
  const moved = useRef(false);
  const move = (to: number) => {
    moved.current = true;
    setPage(to);
  };
  useEffect(() => {
    if (!moved.current || !start.current) return;
    moved.current = false;
    start.current.focus({ preventScroll: true });
    start.current.scrollIntoView?.({ block: "nearest" });
  }, [page]);
  return (
    <>
      {max > 1 && (
        <span
          ref={start}
          className="page-start"
          tabIndex={-1}
          role="group"
          aria-label={"第 " + (page + 1) + " 页，共 " + max + " 页"}
        />
      )}
      {children.slice(page * size, (page + 1) * size)}
      {max > 1 && (
        <div className="page-controls">
          <button
            type="button"
            className="icon"
            aria-label="上一页"
            disabled={!page}
            onClick={() => move(page - 1)}
          >
            <ChevronLeft />
          </button>
          {page + 1} / {max}
          <button
            type="button"
            className="icon"
            aria-label="下一页"
            disabled={page + 1 >= max}
            onClick={() => move(page + 1)}
          >
            <ChevronRight />
          </button>
        </div>
      )}
    </>
  );
}
