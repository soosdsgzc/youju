import { useEffect, useLayoutEffect, useRef, useState, type RefObject } from "react";
import {
  ArrowDown,
  ArrowRight,
  ArrowUp,
  Building2,
  Check,
  ChevronRight,
  CirclePlay,
  Files,
  FileSpreadsheet,
  FileText,
  History,
  LoaderCircle,
  MessageSquareText,
  MessagesSquare,
  Pencil,
  Plus,
  Search,
  X,
} from "lucide-react";
import { customerReply } from "../../lib/assistant";
import { ApiError, uploadKind } from "../../lib/api";
import { threadStatus, threadTitle, type Journal } from "../../lib/conversation";
import { AI, ui, type Session, type Show } from "./shared";
import { CompanyInbox } from "./CompanyInbox";

type Kind = "table" | "chat" | "pair";
const options = [
  { kind: "table", label: "当前任务表", note: "CSV · 任务、责任人、截止日等", icon: FileSpreadsheet },
  { kind: "chat", label: "聊天记录", note: "CSV · 编号、时间、来源、内容", icon: MessageSquareText },
  { kind: "pair", label: "两份一起添加", note: "选择两份 CSV，自动识别表头", icon: Files },
] as const;

function AddMenu({
  anchor,
  close,
  children,
}: {
  anchor: RefObject<HTMLButtonElement | null>;
  close: () => void;
  children: React.ReactNode;
}) {
  const panel = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const dialog = panel.current!;
    dialog.showModal();
    const position = () => {
      const box = anchor.current?.getBoundingClientRect();
      if (!box) return;
      const { height, width } = dialog.getBoundingClientRect();
      dialog.style.left = Math.max(12, Math.min(innerWidth - width - 12, box.left - 6)) + "px";
      dialog.style.top =
        Math.max(
          12,
          box.top > height + 18
            ? box.top - height - 7
            : Math.min(innerHeight - height - 12, box.bottom + 7),
        ) + "px";
    };
    position();
    window.addEventListener("resize", position);
    return () => {
      dialog.close();
      window.removeEventListener("resize", position);
    };
  }, [anchor]);
  return (
    <dialog
      className={ui("attachbox")}
      ref={panel}
      aria-label="添加资料"
      onCancel={(e) => {
        e.preventDefault();
        close();
      }}
      onClick={(e) => {
        if (e.target === panel.current) {
          const b = e.currentTarget.getBoundingClientRect();
          if (e.clientX < b.left || e.clientX > b.right || e.clientY < b.top || e.clientY > b.bottom)
            close();
        }
      }}
    >
      <div className={ui("menu-header")}>
        添加资料
        <button className={ui("icon")} onClick={close} aria-label="关闭">
          <X size={16} />
        </button>
      </div>
      {children}
    </dialog>
  );
}

export function Chips({ s, show, editable = false }: { s: Session; show: Show; editable?: boolean }) {
  const { w } = s;
  return (
    <div className={ui("files")}>
      {options.slice(0, 2).map(({ kind, label, icon: Icon }, i) => {
        if (kind === "pair") return null;
        const chat = kind === "chat";
        const name = chat
          ? w?.files.chat?.name || s.staged?.name
          : w && w.batch_seq > 1
            ? "上批交接任务表"
            : w?.files.task_table.name;
        const attached = chat ? !!w?.files.chat : !!w;
        if (!name) return null;
        return (
          <span className={ui("file", chat ? "f1" : "f0")} key={i}>
            <button
              type="button"
              className={ui("chip-main")}
              aria-label={attached ? "查看" + label + " · " + name : name}
              title={attached ? "查看" + label + " · " + name : "添加任务表后可预览"}
              disabled={!attached}
              onClick={() => show(kind)}
            >
              <Icon size={15} />
              <span>{name}</span>
            </button>
            {editable && (s.canReplace || !w) && (
              <button
                type="button"
                className={ui("icon")}
                disabled={!!s.mode}
                aria-label={"移除" + label}
                onClick={() => s.removeFile(kind)}
              >
                <X size={14} />
              </button>
            )}
          </span>
        );
      })}
    </div>
  );
}

type Props = {
  s: Session;
  show: Show;
  help: () => void;
  onExport: () => void;
  fresh: boolean;
  running: boolean;
  text: string;
  setText: (v: string) => void;
  send: (q: string) => void;
  queue: number;
  showQueue: () => void;
  followSelected: boolean;
  open: boolean;
  setOpen: (v: boolean) => void;
  sending: boolean;
  latest?: string;
  focused?: string | null;
  jump?: () => void;
};
function Composer({
  s,
  show,
  help,
  onExport,
  fresh,
  running,
  text,
  setText,
  send,
  followSelected,
  queue,
  showQueue,
  open,
  setOpen,
  sending,
  latest,
  focused,
  jump,
}: Props) {
  const { w } = s;
  const area = useRef<HTMLTextAreaElement>(null);
  const anchor = useRef<HTMLButtonElement>(null);
  const files = useRef<Partial<Record<Kind, HTMLInputElement>>>({});
  const [fileError, setFileError] = useState("");
  const [companyFilter, setCompanyFilter] = useState<string>();
  const [lookup, setLookup] = useState("");
  const browsing = fresh && !s.canAnalyze && !w && !s.staged;
  const project = w?.company_sources?.[0]?.project;
  useEffect(() => {
    const url = new URL(location.href);
    if (url.searchParams.has("workspace") || url.searchParams.get("panel") !== "connections") return;
    let active = true;
    queueMicrotask(() => {
      if (!active) return;
      url.searchParams.delete("panel");
      history.replaceState(history.state, "", url);
      setCompanyFilter("");
    });
    return () => {
      active = false;
    };
  }, []);
  const [drag, setDrag] = useState(false);
  const close = () => setOpen(false);
  const haveChat = !!(w?.files.chat || s.staged);
  const ready = !!w?.files.chat;
  const correction = !!w?.changed_records.length && !w.analysis;
  const previewOnly = fresh && ready && !correction && !!w.new_record_count && !s.canAnalyze;
  const busy = !!(s.mode && !running) || sending;
  const submit = () => {
    if (busy || s.problem?.refresh) return;
    if (previewOnly) {
      show("materials");
      return;
    }
    if (fresh && !ready) {
      if (browsing) setCompanyFilter(lookup.trim());
      else if (project) setCompanyFilter(project);
      else setOpen(true);
      return;
    }
    if (fresh && correction) {
      s.go("files");
      return;
    }
    if (!fresh && !text.trim()) {
      area.current?.focus();
      return;
    }
    send(text.trim());
  };
  async function choose(list: File[], kind?: Kind) {
    if (!list.length || busy || running) return;
    setFileError("");
    try {
      if (kind === "pair" || (!kind && list.length >= 2)) {
        if (w && !w.analysis && w.batch_seq > 1)
          throw new ApiError("续接核对请只添加本批聊天。换表请先开新对话。");
        await s.ingestPair(list);
        return;
      }
      const file = list[0];
      const detected = await uploadKind(file);
      if (detected === "unknown") throw new ApiError("没有识别出 CSV 表头。请按文件格式示例检查列名。");
      if (kind && detected !== kind)
        throw new ApiError(
          detected === "chat"
            ? "这是聊天记录，请在「聊天记录」里添加。"
            : "这是任务表，请在「当前任务表」里添加。",
        );
      if (w?.analysis && detected === "chat") {
        show("materials");
        return;
      }
      if (detected === "chat" && w?.files.chat && !s.canReplace)
        throw new ApiError("该对话已有聊天记录。请新建对话后添加。");
      if (w && !w.analysis && w.batch_seq > 1 && detected === "table")
        throw new ApiError("续接核对会沿用上批任务表。换表请先开新对话。");
      await s.ingest(detected, file);
    } catch (e) {
      setFileError(e instanceof ApiError ? e.message : "没有读到文件，请重新选择。");
    }
  }
  const sample = fresh && !w && !s.staged;
  const suggestionTask = w?.tasks[0]?.编号;
  const prompt =
    suggestionTask && suggestionTask.length <= 18
      ? "例如，" + suggestionTask + " 的负责人和截止日有变化吗？"
      : "例如，哪些任务换了负责人，哪些有延期风险？";
  const replyPrompt = w && customerReply(w, focused);
  const suggestions = fresh
    ? ["有哪些风险？", "谁接手了？", "整理汇报"]
    : [
        focused
          ? latest && /依据|原话|为什么/.test(latest)
            ? "这项谁跟进？"
            : "这项的依据呢？"
          : "谁要跟进？",
        replyPrompt ? "帮我回复客户" : w?.counts.pending ? "只看待确认" : "有哪些风险？",
        "整理汇报",
        "只看待确认",
        "有哪些风险？",
      ]
        .filter((q, i, items) => items.indexOf(q) === i && (q !== "只看待确认" || !!w?.counts.pending))
        .filter((v) => v !== latest || v === "谁要跟进？")
        .slice(0, 3);
  const starter = (
    <div className={ui(fresh ? "starter-examples" : "suggestions")}>
      {suggestions.map((q) => (
        <button
          key={q}
          aria-pressed={q === "谁要跟进？" ? followSelected : undefined}
          className={ui("qbutton")}
          disabled={busy}
          onClick={() => {
            if (!fresh) send(q === "帮我回复客户" && replyPrompt ? replyPrompt : q);
            else {
              setText(q);
              area.current?.focus();
            }
          }}
        >
          {q === "帮我回复客户" ? <Pencil size={14} /> : q === "整理汇报" ? <FileText size={14} /> : null}
          {q}
        </button>
      ))}
      {jump && (
        <div className={ui("returning")}>
          <button className={ui("jump")} onClick={jump}>
            <ArrowDown size={15} />
            回到最新
          </button>
        </div>
      )}
    </div>
  );
  const cta = browsing
    ? lookup.trim()
      ? "搜索资料"
      : "选择资料"
    : previewOnly
      ? "查看原文"
      : correction
        ? "核对同号更正"
        : ready && !w.new_record_count
          ? "查看已有结果"
          : ready
            ? "开始分析"
            : project
              ? "选择消息"
              : "开始核对";
  const addText = fresh
    ? ready
      ? "已添加 2 份资料"
      : w
        ? "还需聊天记录"
        : s.staged
          ? "还需任务表"
          : "添加资料"
    : "添加资料";
  return (
    <>
      {!fresh && !running && starter}
      {fileError && (
        <div role="alert" className={ui("alert")}>
          <span>{fileError}</span>
          <button className={ui("icon")} aria-label="关闭文件提示" onClick={() => setFileError("")}>
            <X />
          </button>
        </div>
      )}
      <div
        className={ui("composer", fresh && "fresh start-composer", drag && "drag")}
        onDragOver={(event) => {
          event.preventDefault();
          if (!running) setDrag(true);
        }}
        onDragLeave={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget as Node)) setDrag(false);
        }}
        onDrop={(event) => {
          event.preventDefault();
          setDrag(false);
          void choose(Array.from(event.dataTransfer.files));
        }}
      >
        {fresh && (w || s.staged) && <Chips s={s} show={show} editable />}
        {!previewOnly && (!fresh || s.canAnalyze || browsing) && (
          <textarea
            ref={area}
            aria-label={browsing ? "查找获准的资料" : fresh ? "交代核对任务" : "继续提问"}
            placeholder={
              browsing
                ? "搜索项目、来源或批次号，留空查看全部"
                : fresh
                  ? prompt
                  : running
                    ? "可以先追问，核对后回答…"
                    : "继续问有据 AI…"
            }
            enterKeyHint={fresh && ready ? "enter" : "send"}
            maxLength={browsing ? 80 : 600}
            rows={fresh ? 2 : 1}
            value={browsing ? lookup : text}
            onChange={(e) =>
              browsing ? setLookup(e.target.value.replace(/[\r\n]+/g, " ")) : setText(e.target.value)
            }
            onKeyDown={(e) => {
              // The initial analysis can incur a charge. Its own button is the explicit trigger.
              if (fresh && ready) return;
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing && e.keyCode !== 229) {
                e.preventDefault();
                submit();
              }
            }}
          />
        )}
        <div className={ui("wrow")}>
          {running ? (
            <button className={ui("add")} onClick={showQueue}>
              <MessagesSquare size={17} />
              等待回答 · {queue}
            </button>
          ) : (
            <button
              ref={anchor}
              className={ui("add")}
              disabled={busy}
              aria-label="添加资料"
              aria-haspopup="dialog"
              aria-expanded={open}
              onClick={() => {
                setFileError("");
                setOpen(true);
              }}
            >
              <Plus size={19} />
              <span>{addText}</span>
            </button>
          )}
          <div className={ui("fill")} />
          {fresh && (
            <button className={ui("file-guide")} onClick={help}>
              文件格式
            </button>
          )}
          <button
            className={ui("send")}
            disabled={busy || !!s.problem?.refresh}
            title={fresh ? cta : "发送问题"}
            aria-label={fresh ? cta : "发送问题"}
            onClick={submit}
          >
            {fresh && <span>{busy ? "正在载入" : cta}</span>}
            {busy ? (
              <LoaderCircle className="spin" />
            ) : previewOnly ? (
              <ChevronRight size={16} />
            ) : browsing ? (
              <Search size={16} />
            ) : (
              <ArrowUp size={fresh ? 18 : 20} />
            )}
          </button>
        </div>
      </div>
      {options.map(({ kind, label }) => (
        <input
          hidden
          type="file"
          key={kind}
          ref={(el) => {
            files.current[kind] = el ?? undefined;
          }}
          accept=".csv,text/csv"
          multiple={kind === "pair"}
          aria-label={kind === "chat" ? "本批聊天" : "选择" + label}
          onDrop={(event) => {
            event.preventDefault();
            void choose(Array.from(event.dataTransfer.files));
          }}
          onChange={(e) => {
            const list = Array.from(e.target.files || []);
            e.target.value = "";
            void choose(list, kind);
          }}
        />
      ))}
      {open && (
        <AddMenu anchor={anchor} close={close}>
          {options.map(({ kind, label, note, icon: Icon }) => {
            if (w && !w.analysis && w.batch_seq > 1 && kind !== "chat") return null;
            if (!w?.analysis && w?.files.chat && !s.canReplace && kind === "chat") return null;
            const next = kind === "chat" && !!w?.analysis;
            const attached = kind === "table" ? !!w : kind === "chat" ? haveChat : ready;
            return (
              <button
                className={ui("option")}
                data-file={kind}
                key={kind}
                onClick={() => {
                  close();
                  if (next) onExport();
                  else files.current[kind]?.click();
                }}
              >
                <Icon size={19} />
                <span>
                  {next
                    ? "添加下一批聊天"
                    : w?.analysis
                      ? "新对话 · " + label
                      : (attached ? "更换" : "") + label}
                  <small>{next ? "先生成交接文件，再沿用本批任务表" : note}</small>
                </span>
                {attached && fresh ? <Check size={16} /> : <ChevronRight size={16} />}
              </button>
            );
          })}
          <button
            className={ui("option")}
            data-file="company"
            onClick={() => {
              close();
              setCompanyFilter("");
            }}
          >
            <Building2 size={19} />
            <span>
              企业资料
              <small>{s.member ? "查看管理员已授权的资料" : "选用已收到的资料，或接入公司系统"}</small>
            </span>
            <ChevronRight size={16} />
          </button>
          {sample && (
            <button
              className={ui("option")}
              onClick={() => {
                close();
                s.ingest("example");
              }}
            >
              <FileText size={19} />
              <span>
                载入两份示例文件
                <small>{s.canAnalyze ? "可检查格式，再自行决定是否分析" : "可查看原文和文件格式"}</small>
              </span>
              <ChevronRight size={16} />
            </button>
          )}
          <div className={ui("menu-caption")}>本地文件支持 UTF-8 CSV · 每份最多 5 MB</div>
        </AddMenu>
      )}
      {companyFilter !== undefined && (
        <CompanyInbox s={s} initialQuery={companyFilter} close={() => setCompanyFilter(undefined)} />
      )}
      {fresh && s.canAnalyze && starter}
    </>
  );
}

export function InputArea(
  props: Props & {
    journal?: Journal;
    issue?: React.ReactNode;
    sendDemo: () => void;
    withdraw: (id: string) => void;
  },
) {
  const { s, show, fresh, issue, journal } = props;
  const { w } = s;
  const company = w?.company_sources?.[0];
  if (!fresh)
    return (
      <div className={ui("dock column")}>
        {issue}
        <Composer {...props} />
        <div className={ui("fineprint")}>
          {w?.practice
            ? "示例副本 · 操作只保存在本机"
            : props.running
              ? "问题会留在本批，核对后回答"
              : "依据本批资料回答 · 追问不额外计费"}
          {" · "}
          <button className={ui("more-tools")} onClick={() => show("tools")}>
            工作区工具
          </button>
        </div>
      </div>
    );
  return (
    <div className={ui("centered scroll")}>
      <div className={ui("welcome")}>
        <div className={ui("intro-label")}>
          <AI />
        </div>
        <h1>
          {!s.canAnalyze && !w && !s.staged
            ? "今天想查哪份资料？"
            : !s.canAnalyze && w?.files.chat && w.new_record_count
              ? "资料已就绪"
              : company && w?.files.chat
                ? "这批资料，想先核对什么？"
                : w && w.batch_seq > 1
                  ? "继续核对新一批消息"
                  : company
                    ? "任务表已就绪"
                    : "今天想让我帮你核对什么？"}
        </h1>
        <p>
          {!s.canAnalyze && w?.files.chat && w.new_record_count
            ? "点击文件查看原文。如需 AI 分析，请联系管理员开通。"
            : company && w?.files.chat
              ? "已收到 " + w.tasks.length + " 项任务和 " + w.chats.length + " 条消息，点击资料可查看原文。"
              : w && w.batch_seq > 1
                ? "沿用上批交接任务表，添加新的聊天记录即可。"
                : company
                  ? "选择同一项目的群消息，或点 ＋ 添加本地文件。"
                  : !s.canAnalyze
                    ? "可以查看获准的资料。AI 分析尚未开通，可先用示例体验。"
                    : "给我任务表和群聊，我会找出变更和冲突，等你确认后再整理汇报。"}
        </p>
        {issue}
        <Composer {...props} />
        {!w && !s.staged ? (
          <div className={ui("demo-callout")}>
            <button className={ui("primary")} disabled={!!s.mode} onClick={props.sendDemo}>
              <CirclePlay size={17} />
              体验示例
            </button>
            <span>4 项任务 · 6 条消息 · 不计费</span>
          </div>
        ) : (
          <div className={ui("intake-note")}>
            {!!w?.company_sources?.length && (
              <p className={ui("origin-line")}>
                <Building2 size={14} />
                {w.company_sources[0].sample ? "试收样例" : "企业资料"} · {w.company_sources[0].project}
              </p>
            )}
            {w?.files.chat ? (
              <>
                <p>
                  {!s.canAnalyze && w.new_record_count
                    ? "共 " + w.tasks.length + " 项任务和 " + w.chats.length + " 条消息，仅在本机查看。"
                    : w.changed_records.length
                      ? "含 " + w.changed_records.length + " 条同号更正，请先核实。"
                      : w.new_record_count
                        ? "将核对 " +
                          w.new_record_count +
                          " 条新消息。" +
                          (company
                            ? "确认后发给模型，按用量计费。"
                            : "开始后将必要字段发给模型，按用量计费。")
                        : "没有新增消息，直接恢复已核对记录，不调用模型。"}
                </p>
                {(!!w.seen_duplicate_count || !!w.chat_duplicate_count) && (
                  <p>跳过 {w.seen_duplicate_count + w.chat_duplicate_count} 条重复记录。</p>
                )}
              </>
            ) : (
              !company && <p>还需一份{w ? "聊天记录" : "任务表"}，可点 ＋ 添加或拖到输入框。</p>
            )}
            {w && (s.canAnalyze || !w.files.chat || !w.new_record_count) && (
              <button className={ui("text accented")} onClick={() => show("materials")}>
                检查本批资料
                <ArrowRight size={14} />
              </button>
            )}
            {w?.warnings.map((x, i) => (
              <p key={i}>{x}</p>
            ))}
          </div>
        )}
        {!w && s.recent && !s.staged && (
          <button
            className={ui("resume-thread")}
            disabled={!!s.mode}
            onClick={s.resume}
            aria-label="继续上次对话"
            title={s.recentEntry ? threadTitle(s.recentEntry) : "继续上次对话"}
          >
            <History size={17} />
            <span>
              <small>继续上次对话</small>
              {s.recentEntry && <b>{threadTitle(s.recentEntry)}</b>}
            </span>
            {s.recentEntry && (
              <em data-pending={!!s.recentEntry.pending}>{threadStatus(s.recentEntry, s.canAnalyze)}</em>
            )}
            <ArrowRight size={15} />
          </button>
        )}
        {journal?.turns.some((t) => !t.answer) && (
          <div className={ui("queue held-queue")}>
            <div>已保留的追问 · 重新核对后回答</div>
            {journal.turns
              .filter((t) => !t.answer)
              .map((t, i) => (
                <div key={t.id}>
                  <span>{t.question}</span>
                  <button
                    disabled={props.sending}
                    className={ui("text")}
                    aria-label={"撤回第 " + (i + 1) + " 个问题"}
                    onClick={() => props.withdraw(t.id)}
                  >
                    撤回
                  </button>
                </div>
              ))}
          </div>
        )}
      </div>
    </div>
  );
}
