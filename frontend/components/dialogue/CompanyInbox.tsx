import { useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  Building2,
  ChevronRight,
  FileSpreadsheet,
  Inbox,
  LoaderCircle,
  MessageSquareText,
  Plus,
  RefreshCw,
  Search,
  ShieldCheck,
  UsersRound,
  X,
} from "lucide-react";
import { ApiError } from "../../lib/api";
import {
  connections,
  type Delivery,
  type Inbox as Data,
  type Source,
  type InboxStatus,
} from "../../lib/connections";
import { useAccount } from "../accounts/SessionGate";
import { BatchAccess } from "../accounts/BatchAccess";
import { Box, ui, type Session } from "./shared";
import { DownloadKit, NewSource, scopeName, SourceGuide } from "./SourceSetup";
import css from "./company.module.css";

type View =
  | { page: "incoming" | "manage" | "create" }
  | { page: "setup"; id: string }
  | { page: "review"; item: Delivery };

function date(value: string) {
  const t = new Date(value);
  if (!Number.isFinite(t.valueOf())) return value;
  return t.toLocaleString("zh-CN", {
    year: t.getFullYear() !== new Date().getFullYear() ? "numeric" : undefined,
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}
const amount = (item: Delivery) =>
  [item.task_count && item.task_count + " 项任务", item.message_count && item.message_count + " 条消息"]
    .filter(Boolean)
    .join(" · ");

function ReviewDelivery({ item, s, onPick }: { item: Delivery; s: Session; onPick: () => void }) {
  const { w } = s;
  const returning = !!item.workspace_id;
  const attaching = !returning && !item.task_count;
  const switching = !!w && !attaching && item.workspace_id !== w.workspace_id;
  const first = w?.company_sources?.[0];
  const conflict = attaching && first && (first.project !== item.project || first.sample !== item.sample);
  const blocked = w?.write_in_progress
    ? "当前对话正在保存。请等保存完成，再选用企业资料。"
    : !w && s.staged
      ? "对话里还有未保存的本地聊天，请先为它添加任务表，或移除后再选用企业资料。"
      : attaching && !w
        ? "这批只有消息。请先在对话中添加任务表，再回来选择这批消息。"
        : attaching && w?.files.chat
          ? "当前对话已有消息。请先导出并继续下一批，或在新对话中添加任务表。"
          : conflict
            ? "项目名称或试收状态与当前任务表不同，请选择同一项目的资料。"
            : "";
  return (
    <>
      <div className={css.review}>
        <h3>{item.project}</h3>
        <dl>
          <dt>来源</dt>
          <dd>
            {item.name}
            {item.sample && " · 试收样例"}
          </dd>
          <dt>批次</dt>
          <dd>{item.batch_id}</dd>
          <dt>收到时间</dt>
          <dd>{date(item.received_at)}</dd>
          <dt>资料</dt>
          <dd>{amount(item)}</dd>
        </dl>
      </div>
      {blocked ? (
        <p role="status" className={css.notice}>
          {blocked}
        </p>
      ) : (
        <>
          <p className={css.hint}>
            {returning
              ? "已选用过这份资料。将打开原对话的最新进度，不会重复导入。"
              : attaching
                ? "消息会加入「" + w?.files.task_table.name + "」，不会自动分析。"
                : !s.canAnalyze
                  ? "加入后可以查看任务和消息原文。此账号未开通 AI 分析。"
                  : "加入后可先看原文，再决定是否分析。"}
            {switching && "当前对话会保留在历史记录里。"}
            {switching && s.hasUnexported && "当前对话还有未导出结果。"}
          </p>
          <div className={css.actions}>
            <button className={ui("primary")} disabled={!!s.mode} onClick={onPick}>
              {s.mode ? "正在载入" : returning ? "打开原对话" : switching ? "在新对话中打开" : "添加到对话"}
            </button>
          </div>
        </>
      )}
    </>
  );
}

export function CompanyInbox({
  s,
  close,
  initialQuery,
  inline,
}: {
  s: Session;
  close: () => void;
  initialQuery: string;
  inline?: "sources" | "inbox";
}) {
  const canAssign = useAccount()?.user.role === "admin";
  const [data, setData] = useState<Data>();
  const [view, setView] = useState<View>({ page: inline === "sources" ? "manage" : "incoming" });
  const [query, setQuery] = useState(initialQuery);
  const [filter, setFilter] = useState(initialQuery);
  const [status, setStatus] = useState<InboxStatus>("all");
  const [audience, setAudience] = useState<Delivery>();
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [picking, setPicking] = useState(false);
  const panel = useRef<HTMLDivElement>(null);
  const current = view.page === "setup" ? data?.sources.find((x) => x.source_id === view.id) : undefined;
  const incoming = view.page === "incoming";
  const home = incoming || view.page === "manage";
  const back = () => go({ page: view.page === "review" || inline === "inbox" ? "incoming" : "manage" });
  const sources = data?.sources || [];
  const waiting = sources.find((src) => src.enabled);
  const match = !s.w?.files.chat && s.w?.company_sources?.[0];
  const canPair = (row: Delivery) =>
    !!match &&
    !row.workspace_id &&
    !row.task_count &&
    row.project === match.project &&
    row.sample === match.sample;

  function go(next: View) {
    setError("");
    setNote("");
    setView(next);
    setPicking(false);
    requestAnimationFrame(() => {
      const area = panel.current;
      if (!area) return;
      if (area.parentElement) area.parentElement.scrollTop = 0;
      (area.querySelector<HTMLInputElement>("input[name=sourceName]") ?? area).focus({
        preventScroll: true,
      });
    });
  }
  function failure(e: unknown) {
    setError(e instanceof ApiError ? e.message : "读取资料失败，请刷新后再试。");
  }
  useEffect(() => {
    const controller = new AbortController();
    connections
      .list(initialQuery, undefined, controller.signal)
      .then((value) => {
        if (!controller.signal.aborted) setData(value);
      })
      .catch((e) => {
        if (!controller.signal.aborted) failure(e);
      })
      .finally(() => {
        if (!controller.signal.aborted) setBusy(false);
      });
    return () => controller.abort();
  }, [initialQuery]);
  async function act(job: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError("");
    setNote("");
    try {
      await job();
    } catch (e) {
      failure(e);
    } finally {
      setBusy(false);
    }
  }
  function list(search: string, before?: number, tab = status) {
    return tab === "all"
      ? connections.list(search, before)
      : connections.list(search, before, undefined, tab);
  }
  function refresh(search = filter, more = false, tab = status) {
    return act(async () => {
      const before = more ? (data?.before ?? undefined) : undefined;
      const result = await list(search, before, tab);
      setStatus(tab);
      setFilter(search);
      setData(more && data ? { ...result, batches: [...data.batches, ...result.batches] } : result);
    });
  }
  function setup(src: Source) {
    go({ page: "setup", id: src.source_id });
  }
  function assign(item: Delivery) {
    setNote("");
    setAudience(item);
  }
  function create(name: string, scope: Source["scope"]) {
    return act(async () => {
      const result = await connections.create(name, scope);
      go({ page: "manage" });
      setData(await list(filter));
      go({ page: "setup", id: result.source_id });
      setNote("来源已创建。还需由公司接入程序投递资料。");
    });
  }
  function change(src: Source) {
    return act(async () => {
      await connections.change(src);
      setData(await list(filter));
      setNote(src.enabled ? "已暂停新投递，之前的资料和对话仍然保留。" : "已恢复接收。");
    });
  }
  function sample(src: Source) {
    return act(async () => {
      const result = await connections.sample(src.source_id);
      setQuery("");
      setFilter("");
      setStatus("all");
      const overview = await connections.list();
      setData(overview);
      if (inline === "sources") {
        location.hash = "inbox";
        return;
      }
      go({ page: "incoming" });
      setNote(
        result.duplicate ? "已试收过这份样例，沿用原记录。" : "已收到公开样例。试收不代表公司系统已接通。",
      );
    });
  }
  async function pick(item: Delivery) {
    setPicking(true);
    if (await s.fromInbox(item)) close();
  }
  const content = (
    <div
      className={css.surface + (inline ? " " + css.inline : "")}
      ref={panel}
      tabIndex={-1}
      aria-busy={busy || !!s.mode}
    >
      <div className={css.toolbar}>
        {home && (inline || s.member) ? (
          <div className={css.inlineHeading}>
            {incoming ? (
              <>
                <b>{s.member ? "我获准的资料" : "收到的资料"}</b>
                {!!data?.pending && <span>{data.pending} 批待选用</span>}
              </>
            ) : (
              <>
                <b>资料来源</b>
                <span>{sources.length} 个来源</span>
              </>
            )}
            {inline === "inbox" && !s.member && <a href="#sources">接入管理</a>}
            {inline === "sources" && !s.member && (
              <button
                className={ui("secondary sm") + " " + css.createInline}
                disabled={busy}
                onClick={() => go({ page: "create" })}
              >
                <Plus size={15} />
                添加来源
              </button>
            )}
          </div>
        ) : home ? (
          <div role="group" aria-label="企业资料视图" className={css.view}>
            <button aria-pressed={incoming} onClick={() => go({ page: "incoming" })} disabled={busy}>
              收到的资料{!!data?.pending && <span>{data.pending}</span>}
            </button>
            <button aria-pressed={!incoming} onClick={() => go({ page: "manage" })} disabled={busy}>
              接入管理
            </button>
          </div>
        ) : (
          <button className={ui("text")} onClick={back} disabled={busy || !!s.mode}>
            <ArrowLeft size={16} />
            {view.page === "review" || inline === "inbox" ? "收到的资料" : "接入管理"}
          </button>
        )}
        {view.page !== "create" && view.page !== "review" && (
          <button
            className={ui("icon")}
            aria-label="刷新企业资料"
            title="刷新企业资料"
            disabled={busy}
            onClick={() => refresh()}
          >
            {busy ? <LoaderCircle className="spin" size={16} /> : <RefreshCw size={16} />}
          </button>
        )}
      </div>
      {(error || (picking && s.problem)) && (
        <div role="alert" className={css.alert}>
          {error || s.problem?.message}
          {!data && (
            <button className={ui("text")} disabled={busy} onClick={() => refresh()}>
              重试
            </button>
          )}
        </div>
      )}
      {note && (
        <div className={css.notice} role="status">
          {note}
        </div>
      )}
      {busy && !data && (
        <p className={css.hint} role="status">
          正在读取本机资料…
        </p>
      )}
      {data && incoming && (
        <>
          {s.member && !data.batches.length && !filter && status === "all" ? (
            <div className={css.start}>
              <div className={css.symbol}>
                <Inbox size={23} />
              </div>
              <h3>暂无可查看的资料</h3>
              <p>这里只显示管理员授权的批次。请联系管理员确认资料范围，授权后重新登录即可查看。</p>
            </div>
          ) : !s.member && !sources.length ? (
            <div className={css.start}>
              <div className={css.symbol}>
                <Building2 size={23} />
              </div>
              <h3>把公司的资料接到这里</h3>
              <p>让公司的系统把任务表、项目群消息送到有据。收到后先在本机预览，由你决定是否交给 AI。</p>
              <div className={css.actions}>
                <button className={ui("primary")} disabled={busy} onClick={() => go({ page: "create" })}>
                  <Plus size={16} />
                  添加来源
                </button>
                <DownloadKit />
              </div>
            </div>
          ) : !data.batches.length && !filter && status === "all" ? (
            <div className={css.start}>
              <div className={css.symbol}>
                <Inbox size={23} />
              </div>
              <h3>{waiting ? "等待第一批资料" : "已暂停接收"}</h3>
              <p>
                {waiting
                  ? "公司系统投递后，点刷新就能看到。也可以先用公开样例体验接收流程。"
                  : "在接入管理中恢复来源后，就能接收新资料。"}
              </p>
              <div className={css.actions}>
                {waiting && (
                  <button className={ui("primary")} disabled={busy} onClick={() => sample(waiting)}>
                    试收公开样例
                  </button>
                )}
                <button
                  className={ui("secondary")}
                  disabled={busy}
                  onClick={() => (waiting ? setup(waiting) : go({ page: "manage" }))}
                >
                  {waiting ? "查看接入说明" : "管理来源"}
                </button>
              </div>
            </div>
          ) : (
            <>
              <form
                className={css.search}
                onSubmit={(e) => {
                  e.preventDefault();
                  void refresh(query.trim());
                }}
              >
                <Search size={16} />
                <input
                  placeholder="搜索项目、来源或批次号"
                  aria-label="搜索企业资料"
                  value={query}
                  maxLength={80}
                  onChange={(e) => setQuery(e.target.value)}
                />
                {(query || filter) && (
                  <button
                    type="button"
                    aria-label="清除搜索"
                    className={ui("icon")}
                    disabled={busy}
                    onClick={() => {
                      setQuery("");
                      void refresh("");
                    }}
                  >
                    <X size={14} />
                  </button>
                )}
                <button type="submit" className={ui("text")} disabled={busy}>
                  搜索
                </button>
              </form>
              <div className={css.filters} role="group" aria-label="按选用状态筛选">
                {(["all", "pending", "used"] as const).map((key) => (
                  <button
                    key={key}
                    type="button"
                    aria-pressed={key === status}
                    disabled={busy}
                    onClick={() => void refresh(query.trim(), false, key)}
                  >
                    {key === "all" ? "全部" : key === "pending" ? "待选用" : "已加入"}
                  </button>
                ))}
              </div>
              {status !== "used" && match && filter === match.project && !data.batches.some(canPair) ? (
                <p role="status" className={css.hint}>
                  {data.before
                    ? "本页没有可加入的消息，可加载更早的资料。"
                    : "还没有可加入的消息。公司投递后点刷新，或回到对话添加本地聊天记录。"}
                </p>
              ) : (
                !data.batches.length && (
                  <p role="status" className={css.hint}>
                    {filter
                      ? "没有匹配的资料，换个关键词试试。"
                      : status === "pending"
                        ? "没有待选用的资料。"
                        : "还没有加入对话的资料。"}
                  </p>
                )
              )}
              <ul className={css.rows}>
                {data.batches.map((b) => (
                  <li key={b.receipt_id} className={css.batchRow}>
                    <button
                      className={css.row}
                      disabled={busy}
                      onClick={() => go({ page: "review", item: b })}
                    >
                      <span className={css.symbol}>
                        {b.task_count ? <FileSpreadsheet size={18} /> : <MessageSquareText size={18} />}
                      </span>
                      <span className={css.info}>
                        <span>
                          <b>{b.project}</b>
                          {b.sample && <em>试收</em>}
                        </span>
                        <span>{amount(b)}</span>
                        <small>
                          {b.name} · {b.batch_id} · {date(b.received_at)}
                        </small>
                      </span>
                      <span className={b.workspace_id ? css.used : css.new}>
                        {b.workspace_id ? "已加入" : canPair(b) ? "可加入" : "待选用"}
                      </span>
                      <ChevronRight size={15} />
                    </button>
                    {canAssign && (
                      <button
                        type="button"
                        className={css.batchAccess}
                        onClick={() => assign(b)}
                        title="查看和分配本批权限"
                        aria-label={"管理查看权限，" + b.project + "，" + b.batch_id}
                        disabled={busy}
                      >
                        <UsersRound size={16} />
                        <span>权限</span>
                      </button>
                    )}
                  </li>
                ))}
              </ul>
              {!!data.before && (
                <button className={ui("text")} disabled={busy} onClick={() => refresh(filter, true)}>
                  加载更早的资料
                </button>
              )}
            </>
          )}
        </>
      )}
      {data && !s.member && view.page === "manage" && (
        <>
          {!inline && (
            <div className={css.section}>
              <h3>资料来源</h3>
              <button className={ui("secondary sm")} disabled={busy} onClick={() => go({ page: "create" })}>
                <Plus size={15} />
                添加来源
              </button>
            </div>
          )}
          {!sources.length && (
            <p className={css.hint}>为每套系统单独添加一个来源，指定允许发送的资料。接入后可随时暂停。</p>
          )}
          <ul className={css.rows}>
            {sources.map((src) => (
              <li key={src.source_id}>
                <button className={css.row} disabled={busy} onClick={() => setup(src)}>
                  <span className={css.symbol}>
                    <Building2 size={18} />
                  </span>
                  <span className={css.info}>
                    <b>{src.name}</b>
                    <small>
                      {scopeName[src.scope]}
                      {src.last_received ? " · 最近收到 " + date(src.last_received) : " · 尚无正式投递"}
                    </small>
                  </span>
                  <span className={src.enabled ? css.new : css.used}>
                    {src.enabled ? (src.received ? "已收 " + src.received + " 批" : "待投递") : "已暂停"}
                  </span>
                  <ChevronRight size={15} />
                </button>
              </li>
            ))}
          </ul>
          <div className={css.manageKit}>
            <DownloadKit />
            <small>接口文档、样例和本机接入工具</small>
          </div>
        </>
      )}
      {!s.member && view.page === "create" && <NewSource busy={busy} create={create} />}
      {!s.member && data && current && (
        <SourceGuide
          key={current.source_id + "-" + current.version}
          source={current}
          endpoint={data.endpoint}
          change={change}
          sample={sample}
          busy={busy}
        />
      )}
      {view.page === "review" && (
        <>
          <ReviewDelivery item={view.item} s={s} onPick={() => pick(view.item)} />
          {canAssign && (
            <button
              className={css.manageBatch}
              disabled={busy || !!s.mode}
              onClick={() => assign(view.item)}
            >
              <UsersRound size={16} />
              管理查看权限
            </button>
          )}
        </>
      )}
      {audience && canAssign && (
        <BatchAccess
          key={audience.receipt_id}
          batch={audience}
          close={() => setAudience(undefined)}
          saved={(result) => {
            setAudience(undefined);
            setNote(result);
            requestAnimationFrame(() =>
              panel.current
                ?.querySelector<HTMLElement>('[role="status"]')
                ?.scrollIntoView?.({ block: "nearest" }),
            );
          }}
        />
      )}
      <div className={css.foot}>
        <ShieldCheck size={14} />
        仅本机接收 · 不自动分析或回写
      </div>
    </div>
  );
  return inline ? (
    content
  ) : (
    <Box title="企业资料" close={s.mode || (busy && data) ? () => {} : close} wide>
      {content}
    </Box>
  );
}
