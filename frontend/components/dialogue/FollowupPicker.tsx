import { ArrowRight } from "lucide-react";
import type { Workspace } from "../../lib/api";
import { findings } from "../../lib/assistant";
import { type Session, ui } from "./shared";

export function FollowupPicker({
  s,
  w,
  owner,
  taskId,
  select,
}: {
  s: Session;
  w: Workspace;
  owner?: string | null;
  taskId?: string | null;
  select: (owner?: string | null) => void;
}) {
  const followups = findings(w).followups.filter((f) => !taskId || f.taskId === taskId);
  const counts = new Map<string | null, number>();
  for (const f of followups) {
    const key = f.owner ?? null;
    counts.set(key, (counts.get(key) ?? 0) + 1);
  }
  if (!counts.size) return null;
  const chosen = owner !== undefined ? followups.filter((f) => (f.owner ?? null) === owner) : [];
  return (
    <div className={ui("by-owner")}>
      <small>按跟进人查看</small>
      <div className={ui("suggestions")}>
        {Array.from(counts, ([name, count]) => (
          <button
            key={name ?? "unassigned"}
            className={ui("qbutton")}
            aria-pressed={name === owner}
            onClick={() => select(name === owner ? undefined : name)}
          >
            {name ?? "待分配"} {count}
          </button>
        ))}
      </div>
      {chosen.map((f) => (
        <button
          className={ui("source-go")}
          key={f.key}
          onClick={() =>
            s.go(f.decision ? "history" : "items", f.taskId ?? undefined, f.target ?? f.decision?.id)
          }
          aria-label="去跟进"
        >
          <span>{f.title}</span>去跟进
          <ArrowRight size={14} />
        </button>
      ))}
    </div>
  );
}
