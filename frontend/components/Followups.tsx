import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { ArrowRight, Check, ChevronRight, Search, Clock3, RotateCcw } from "lucide-react";
import type { Action, ActionSuggestion, Item, Workspace } from "../lib/api";
import { recordKey, states } from "../lib/review";
import { Heading, Modal, Pages, Quotes } from "./Common";
import type { Navigate } from "./Navigation";

type Props = {
  w: Workspace;
  busy: boolean;
  error: ReactNode;
  stale?: boolean;
  go: Navigate;
  resolve: (id: string, value: string, refs: string[]) => Promise<boolean>;
  closeAction: (id: string, value: string, refs: string[]) => Promise<boolean>;
  dismissSuggestion: (actionId: string) => Promise<boolean>;
  undoMerge: (reminderId: string) => Promise<boolean>;
};
const kind = (item: Item) => (item.kind === "to_create" ? "待建任务" : "待核实线索");
const taskLabel = (w: Workspace, id?: string | null) => {
  const t = w.tasks.find((x) => x.编号 === id);
  return t ? `${t.编号} ${t.工作项}` : "全表事项";
};

function EvidencePicker({
  w,
  linked,
  selected,
  setSelected,
}: {
  w: Workspace;
  linked: string[];
  selected: string[];
  setSelected: (ids: string[]) => void;
}) {
  const [query, setQuery] = useState("");
  // 在本批和已有记录里检索，版本不同的同号消息不能合并。
  const index = useMemo(() => {
    const map = new Map<string, string>();
    for (const r of w.chats) {
      const id = recordKey(w, r.编号);
      map.set(id, [id, r.来源, r.时间, r.内容].join(" ").toLowerCase());
    }
    for (const [id, q] of Object.entries(w.history.quotes)) {
      map.set(id, [id, q.source, q.time, q.content].join(" ").toLowerCase());
    }
    return map;
  }, [w]);
  const options = Array.from(new Set([...linked.filter(Boolean), ...index.keys()]));
  const key = query.trim().toLowerCase();
  const matches = key ? options.filter((id) => (index.get(id) ?? id.toLowerCase()).includes(key)) : options;
  if (!options.length) return null;
  return (
    <details className="fold">
      <summary>关联原话（可选） · {selected.length}</summary>
      {options.length > 8 && (
        <label className="task-search">
          <Search />
          <input
            type="search"
            aria-label="搜索关联原话"
            placeholder="编号、发言人或原话"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") e.preventDefault();
            }}
          />
        </label>
      )}
      {!matches.length && <p role="status">没有匹配的原话</p>}
      <Pages key={query} size={8}>
        {matches.map((id) => (
          <label className="check" key={id}>
            <input
              type="checkbox"
              checked={selected.includes(id)}
              onChange={(e) =>
                setSelected(e.target.checked ? [...selected, id] : selected.filter((v) => v !== id))
              }
            />
            <Quotes w={w} ids={[id]} />
          </label>
        ))}
      </Pages>
    </details>
  );
}

function CloseAction({
  w,
  action,
  suggestion,
  busy,
  stale,
  error,
  closeAction,
  close,
}: Omit<Props, "go" | "resolve" | "dismissSuggestion" | "undoMerge"> & {
  action: Action;
  suggestion?: ActionSuggestion;
  close: () => void;
}) {
  const [text, setText] = useState(suggestion?.resolution ?? "");
  const [refs, setRefs] = useState<string[]>(suggestion?.evidence_ids ?? action.evidence_ids ?? []);
  return (
    <Modal title="收起跟进动作" blocked={busy} onClose={close}>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          if (!stale && text.trim() && (await closeAction(action.id, text.trim(), refs))) close();
        }}
      >
        <div className="dialog-body">
          <p>
            <code>{action.id}</code>　{action.summary}
          </p>
          {suggestion && (
            <p className="notes">
              根据新依据，系统建议可收起为「{suggestion.resolution}」。确认后动作只留历史，下一批不再催办。
            </p>
          )}
          <p className="muted">记录真实处理结果，不会修改任务表任何业务字段。</p>
          <label className="entry">
            处理结果
            <textarea rows={3} required value={text} onChange={(e) => setText(e.target.value)} />
          </label>
          <EvidencePicker
            w={w}
            linked={[...action.evidence_ids, ...(suggestion?.evidence_ids ?? [])]}
            selected={refs}
            setSelected={setRefs}
          />
          {error}
        </div>
        <div className="dialog-actions">
          <button type="button" className="secondary" disabled={busy} onClick={close}>
            取消
          </button>
          <button className="primary" disabled={busy || stale || !text.trim()}>
            <Check />
            确认收起
          </button>
        </div>
      </form>
    </Modal>
  );
}

function Resolve({
  w,
  busy,
  error,
  stale,
  resolve,
  item,
  close,
}: Omit<Props, "go" | "closeAction" | "dismissSuggestion" | "undoMerge"> & {
  item: Item;
  close: () => void;
}) {
  const [text, setText] = useState("");
  const [refs, setRefs] = useState<string[]>([]);
  return (
    <Modal title="记录处理结果" blocked={busy} onClose={close}>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          if (!stale && item.state === "open" && text.trim() && (await resolve(item.id, text.trim(), refs)))
            close();
        }}
      >
        <div className="dialog-body">
          <p>{item.summary}</p>
          <p className="muted">收起后保留处理记录，无法撤销。此操作不会在表里新增任务。</p>
          <label className="entry">
            处理去向或核实依据
            <textarea rows={3} required value={text} onChange={(e) => setText(e.target.value)} />
          </label>
          <EvidencePicker w={w} linked={item.evidence_ids} selected={refs} setSelected={setRefs} />
          {item.state === "closed" && <p>这条线索已收起，草稿未覆盖新结果。</p>}
          {error}
        </div>
        <div className="dialog-actions">
          <button type="button" className="secondary" disabled={busy} onClick={close}>
            取消
          </button>
          <button className="primary" disabled={busy || stale || !text.trim() || item.state === "closed"}>
            确认收起
          </button>
        </div>
      </form>
    </Modal>
  );
}

export function Followups({ risks, focus, ...props }: Props & { risks: boolean; focus?: string }) {
  const { w, go, busy, stale, error, closeAction, dismissSuggestion, undoMerge } = props;
  const focused = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!focus || !focused.current) return;
    focused.current.focus({ preventScroll: true });
    focused.current.scrollIntoView({ block: "center" });
  }, [focus, risks]);
  const jump = (id: string) => (focus === id ? { ref: focused, tabIndex: -1 } : {});
  const back = (id: string) =>
    focus === id &&
    w.analysis && (
      <button className="quiet" onClick={() => go("brief")}>
        返回 AI 助理
      </button>
    );
  const [chosen, setChosen] = useState("");
  const [chosenAction, setChosenAction] = useState<{
    action: Action;
    suggestion?: ActionSuggestion;
  }>();
  const selected = w.items.find((i) => i.id === chosen);
  const suggestions = w.action_suggestions ?? [];
  const openActions = (w.actions ?? []).filter((a) => a.state === "open");
  const openItems = w.items.filter((i) => i.state === "open");
  const currentRisks = w.risks.filter((r) => r.origin === "current");
  const closedActions = (w.actions ?? []).filter((a) => a.state === "closed");
  const deferredCorrections = w.deferred_corrections ?? [];
  const merge = (w.merges ?? [])[0];

  const renderAction = (action: Action) => (
    <article className="detail action-card" key={action.id} {...jump(action.id)}>
      <div className="eyebrow">
        跟进动作　·　{action.origin === "history" ? "上批带入" : "本批"}　<code>{action.id}</code>
      </div>
      <h3>{action.summary}</h3>
      <div className="meta-chips">
        <span>
          跟进人 <b>{action.owner || "未定"}</b>
        </span>
        <span>
          时间 <b>{action.due || "未定"}</b>
        </span>
        {action.task_id && <code>{taskLabel(w, action.task_id)}</code>}
      </div>
      {action.reason && <p>{action.reason}</p>}
      <Quotes w={w} ids={action.evidence_ids} />
      {action.state === "closed" ? (
        <>
          <p>
            <Check /> 已收起　{action.resolution}
          </p>
          <Quotes w={w} ids={action.resolution_evidence_ids ?? []} />
        </>
      ) : (
        <button className="secondary" onClick={() => setChosenAction({ action })}>
          记录结果并收起 <ChevronRight />
        </button>
      )}
      {back(action.id)}
    </article>
  );

  const renderItem = (item: Item) => (
    <article className="detail" key={item.id} {...jump(item.id)}>
      <div className="eyebrow">
        {kind(item)}　·　{item.origin === "history" ? "上批带入" : "本批"}　<code>{item.id}</code>
      </div>
      <h3>{item.summary}</h3>
      {(item.owner || item.due) && (
        <p>
          负责人　{item.owner || "未定"}　　截止日　{item.due || "未定"}
        </p>
      )}
      {item.reason && <p>{item.reason}</p>}
      {item.questions?.map((v) => (
        <p key={v}>{v}</p>
      ))}
      <Quotes w={w} ids={item.evidence_ids} />
      {item.state === "closed" ? (
        <>
          <p>处理结果　{item.resolution}</p>
          <Quotes w={w} ids={item.resolution_evidence_ids ?? []} />
        </>
      ) : (
        <button className="secondary" onClick={() => setChosen(item.id)}>
          记录结果并收起 <ChevronRight />
        </button>
      )}
      {back(item.id)}
    </article>
  );

  const riskList = risks
    ? currentRisks.map((r) => (
        <article className="detail" key={r.id} {...jump(r.id)}>
          <div className="eyebrow">
            <code>{r.task_id || r.id}</code>　{w.tasks.find((t) => t.编号 === r.task_id)?.工作项}
          </div>
          <h3>{r.summary}</h3>
          {r.next_action && <p>建议跟进　{r.next_action}</p>}
          <Quotes w={w} ids={r.evidence_ids} />
          {r.task_id && (
            <button className="quiet" onClick={() => go("results", r.task_id!)}>
              查看任务现状 <ArrowRight />
            </button>
          )}
          {back(r.id)}
        </article>
      ))
    : [];
  const archive = risks
    ? w.risks
        .filter((r) => r.origin === "history")
        .map((r) => (
          <article className="detail" key={r.id}>
            <h3>{r.summary}</h3>
            <p>{r.next_action}</p>
            <Quotes w={w} ids={r.evidence_ids} />
          </article>
        ))
    : [...w.items.filter((i) => i.state === "closed").map(renderItem), ...closedActions.map(renderAction)];

  return (
    <>
      <Heading
        eyebrow={risks ? "风险提醒" : "待办与跟进"}
        title={risks ? "需要留意的分歧" : "还需要跟进的事项"}
        sub={
          risks
            ? "核对不同说法和后续动作。提醒本身不会更改任务表。"
            : "跟进动作、待建任务、待核实线索和暂缓更正分开保留。未收起的事项会带入下一批。"
        }
      />
      {!risks && (
        <>
          {suggestions.length > 0 && (
            <section className="suggestions" aria-label="可收起的跟进动作">
              <div className="suggestions-head">
                <span className="eyebrow">
                  <Clock3 /> 新依据可能已解决旧动作 · {suggestions.length} 条
                </span>
                <p>确认后才会收起。暂不收起的动作会带入下一批。</p>
              </div>
              {suggestions.map((s) => {
                const action = (w.actions ?? []).find((a) => a.id === s.action_id);
                if (!action) return null;
                return (
                  <article className="suggestion-card" key={s.id}>
                    <div>
                      <span className="eyebrow">
                        <code>{action.id}</code> 原动作
                      </span>
                      <h3>{action.summary}</h3>
                      <p>
                        建议记录为 <b>{s.resolution}</b>
                      </p>
                      {s.reason && <p className="muted">{s.reason}</p>}
                      <Quotes w={w} ids={s.evidence_ids} />
                    </div>
                    <div className="suggestion-actions">
                      <button
                        className="quiet"
                        disabled={busy || stale}
                        onClick={() => dismissSuggestion(action.id)}
                      >
                        暂不收起
                      </button>
                      <button
                        className="primary"
                        disabled={busy || stale}
                        onClick={() => setChosenAction({ action, suggestion: s })}
                      >
                        <Check /> 确认收起
                      </button>
                    </div>
                  </article>
                );
              })}
            </section>
          )}

          <h3 className="followup-heading">
            跟进动作 · {openActions.length}
            <small>跟进人或时间不明确时保留「未定」，不新增任务表行。</small>
          </h3>
          {openActions.length ? (
            <Pages key={"actions-" + focus} size={8} startAt={openActions.findIndex((a) => a.id === focus)}>
              {openActions.map(renderAction)}
            </Pages>
          ) : (
            <p className="notes">暂无未收起的跟进动作。</p>
          )}

          <h3 className="followup-heading">待建任务与待核实线索 · {openItems.length}</h3>
          {openItems.length ? (
            <Pages key={"items-" + focus} size={8} startAt={openItems.findIndex((i) => i.id === focus)}>
              {openItems.map(renderItem)}
            </Pages>
          ) : (
            <p className="notes">暂无待跟进的全表事项。</p>
          )}

          {deferredCorrections.length > 0 && (
            <section className="deferred-corrections" aria-label="暂缓的更正">
              <h3 className="followup-heading">
                暂缓的更正 · {deferredCorrections.length}
                <small>已明确暂缓的新内容，不采用也不静默跳过</small>
              </h3>
              {deferredCorrections.map((c, i) => (
                <article
                  className="detail correction-reminder"
                  key={c.evidence_key}
                  {...jump("correction-" + i)}
                >
                  <div className="eyebrow">
                    同号更正　·　{states.deferred}　<code>{c.record_id}</code>
                  </div>
                  <h3>{c.reason}</h3>
                  <details className="fold" open>
                    <summary>并排对照旧版本与新内容</summary>
                    <div className="correction-grid">
                      <div className="correction-side old">
                        <h4>旧版本</h4>
                        {c.old_quote ? (
                          <Quotes w={w} ids={[c.record_id]} />
                        ) : (
                          <p className="muted">仅存旧版本指纹，未载入旧原话。</p>
                        )}
                      </div>
                      <div className="correction-side fresh">
                        <h4>暂缓的新内容</h4>
                        <Quotes w={w} ids={[c.evidence_key]} />
                      </div>
                    </div>
                  </details>
                  {back("correction-" + i)}
                </article>
              ))}
            </section>
          )}

          {merge && (
            <div className="merge-undo">
              <span>本批有继续暂缓合并到旧提醒的记录。</span>
              <button className="quiet" disabled={busy || stale} onClick={() => undoMerge(merge.reminder_id)}>
                <RotateCcw />
                撤销本次合并 · {merge.reminder_id}
              </button>
            </div>
          )}
        </>
      )}
      {risks &&
        (riskList.length ? (
          <Pages key={"risks-" + focus} size={8} startAt={currentRisks.findIndex((r) => r.id === focus)}>
            {riskList}
          </Pages>
        ) : (
          <p className="notes">暂无新增风险。</p>
        ))}
      {archive.length > 0 && (
        <details className="fold">
          <summary>
            {risks ? "历史风险" : "已收起"} · {archive.length}
          </summary>
          <Pages size={8}>{archive}</Pages>
        </details>
      )}
      <div className="controls">
        <button
          className="secondary"
          onClick={() => go(w.analysis ? (w.counts.pending ? "review" : "results") : "files")}
        >
          返回{w.analysis ? (w.counts.pending ? "核对" : "结果") : "导入"} <ArrowRight />
        </button>
      </div>
      {selected && <Resolve {...props} item={selected} close={() => setChosen("")} />}
      {chosenAction && (
        <CloseAction
          w={w}
          action={chosenAction.action}
          suggestion={chosenAction.suggestion}
          busy={busy}
          stale={stale}
          error={error}
          closeAction={closeAction}
          close={() => setChosenAction(undefined)}
        />
      )}
    </>
  );
}
