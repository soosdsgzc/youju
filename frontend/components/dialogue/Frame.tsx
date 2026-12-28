import {
  Activity,
  Check,
  ChevronDown,
  ChevronRight,
  CirclePlay,
  ClipboardCheck,
  Files,
  FileText,
  Flag,
  History,
  ListChecks,
  MoreHorizontal,
  PanelRightClose,
  PanelRightOpen,
  ShieldCheck,
  SquarePen,
} from "lucide-react";
import { TopBar } from "../accounts/TopBar";
import { useAccount } from "../accounts/SessionGate";
import { current } from "../../lib/review";
import { type Session, type Show, ui } from "./shared";

export function Header({
  s,
  show,
  start,
  replay,
  running,
}: {
  s: Session;
  show: Show;
  start: () => void;
  replay: () => void;
  running: boolean;
}) {
  const { w } = s;
  const account = useAccount();
  const title = w?.practice
    ? "项目群 · 进展核对"
    : w
      ? (w.company_sources?.[0]?.project ||
          (w.files.chat?.name || w.files.task_table.name).replace(/\.csv$/i, "")) +
        " · 第 " +
        w.batch_seq +
        " 批"
      : "新对话";
  return (
    <TopBar
      pending={s.inboxCount}
      actions={
        <div className={ui("top-actions")}>
          {w?.analysis && !running && (
            <button onClick={replay} className={ui("replay")} aria-label="回放执行" title="回放执行">
              <CirclePlay size={16} />
              <span>
                回放<span className={ui("long-name")}>执行</span>
              </span>
            </button>
          )}
          {w && (
            <button
              className={ui("top-nav short-tools")}
              onClick={() => show("tools")}
              aria-label="工作区操作"
            >
              <MoreHorizontal size={16} />
            </button>
          )}
          <button
            className={ui("top-nav")}
            onClick={() => show("history")}
            title="历史对话"
            aria-label="历史对话"
          >
            <History size={16} />
            <span>历史对话</span>
          </button>
          <button
            className={ui("top-nav")}
            onClick={start}
            disabled={!!s.mode && !running}
            title="新对话"
            aria-label="新对话"
          >
            <SquarePen size={16} />
            <span>新对话</span>
          </button>
        </div>
      }
    >
      {(w || !account) && (
        <>
          <span className={ui("title-divider vert")} />
          {w ? (
            <button
              className={ui("title menu-trigger")}
              onClick={() => show("tools")}
              title="工作区工具"
              aria-label="打开工作区菜单"
            >
              <span>{title}</span>
              <ChevronDown size={14} />
            </button>
          ) : (
            <span className={ui("title")}>{title}</span>
          )}
          {w?.practice && <span className={ui("demo-tag")}>示例</span>}
        </>
      )}
    </TopBar>
  );
}

const phases = [
  ["读取资料", "读资料", "添加任务表和聊天"],
  ["比对任务", "查变更", "对照负责人和交付时间"],
  ["核实风险", "查风险", "核对相互矛盾的说法"],
  ["确认变更", "确认", "逐项决定是否更新"],
  ["交接汇报", "汇报", "整理进展和跟进人"],
];
const icons = [Files, ListChecks, Flag, ClipboardCheck, FileText];

type MeterProps = {
  s: Pick<Session, "w" | "canAnalyze" | "staged">;
  playing: boolean;
  paused: boolean;
  running: boolean;
  step: number;
  folded: boolean;
  fold: () => void;
  choose: (i: number) => void;
  show: Show;
  count: number;
};
export function Meter({
  s,
  playing,
  paused,
  running,
  step,
  folded,
  fold,
  choose,
  show,
  count,
}: MeterProps) {
  const { w } = s;
  const fresh = !running && !w?.analysis;
  const all = w ? current(w).length : 0,
    left = w?.counts.pending ?? 0,
    done = all - left;
  const attachments = Number(!!w) + Number(!!(w?.files.chat || s.staged));
  const facts = [
    attachments + " 份文件，已读入",
    w?.tasks.length + " 项任务 · " + w?.chats.length + " 条消息",
    "发现 " + (w?.risks.filter((r) => r.origin === "current").length ?? 0) + " 处风险",
    done + " / " + all + " 条已处理",
    left ? "可预览草稿" : w?.exported.available ? "已生成交接文件" : "汇报已就绪",
  ];
  const browsing = fresh && !s.canAnalyze && !attachments;
  const status = browsing
    ? "查看模式"
    : fresh
      ? attachments === 2
        ? "资料已就绪"
        : attachments
          ? "还需一份资料"
          : "尚未开始"
      : playing
        ? paused
          ? "回放已暂停"
          : "正在回放"
        : running
          ? "执行中"
          : left
            ? "待你确认"
            : "已处理";
  const active = fresh ? 0 : running ? step : left ? 3 : 4;
  return (
    <div className={ui("meter")} role="complementary" aria-label="本次执行进度">
      <div className={ui("meter-head")}>
        <Activity size={18} />
        <strong>{browsing ? "AI 核对流程" : "执行进度"}</strong>
        <span className={ui("fill")} />
        <button className={ui("icon shrink")} onClick={fold} aria-label="收起进度">
          <PanelRightClose size={16} />
        </button>
      </div>
      <div className={ui("progress-cap")}>
        <span>{status}</span>
        <span>
          {browsing
            ? "可用示例体验"
            : fresh
              ? attachments === 2
                ? !s.canAnalyze
                  ? "仅可预览"
                  : "等你开始"
                : attachments
                  ? w
                    ? "请添加聊天记录"
                    : "请添加任务表"
                  : "添加资料后开始"
              : running
                ? "第 " + (step + 1) + " 步"
                : left
                  ? "还有 " + left + " 条更新"
                  : all + " 条建议已核对"}
        </span>
      </div>
      <ol className={ui("phases")}>
        {phases.map(([title, tiny, hint], i) => {
          const complete = !fresh && (i < active || (!running && !left && i === 4));
          const here = !fresh && i === active;
          const note = fresh
            ? i
              ? hint
              : attachments
                ? "已添加 " + attachments + " / 2 份"
                : browsing
                  ? "选择获准的资料"
                  : "点 ＋ 添加两份资料"
            : !running || complete || playing
              ? facts[i]
              : here
                ? ["读取文件与历史记录", "比对任务与消息", "校验建议和原话", "整理核对结果"][i]
                : "等待上一步";
          const Icon = icons[i];
          return (
            <li key={title} className={ui(complete && "done", here && "here")}>
              <button
                className={ui("phase")}
                onClick={() => choose(i)}
                disabled={fresh ? i > 0 : running && !playing && i > 0}
                aria-current={here ? "step" : undefined}
                title={title + " · " + note}
                aria-label={i === 4 && !fresh ? "整理进展汇报" : title + "，" + note}
              >
                <span className={ui("dot")}>
                  {complete ? <Check size={14} /> : here ? <i className={ui("pulse")} /> : i + 1}
                </span>
                {folded && (
                  <span className={ui("fold-icon")}>
                    <Icon size={18} />
                  </span>
                )}
                <span className={ui("phase-copy")}>
                  <b>
                    <span>{title}</span>
                    <span>{i === 3 && !fresh && !running ? (left ? "待确认" : "已处理") : tiny}</span>
                  </b>
                  <small>{note}</small>
                  {i === 3 && !running && left > 0 && (
                    <span className={ui("ticks")}>
                      {Array.from({ length: Math.min(20, all) }, (_, n) => (
                        <i
                          key={n}
                          className={ui(n < Math.floor((done * Math.min(20, all)) / all) && "on")}
                        />
                      ))}
                    </span>
                  )}
                </span>
                <ChevronRight size={14} />
              </button>
            </li>
          );
        })}
      </ol>
      {fresh ? (
        <span className={ui("local-only")}>
          <ShieldCheck size={15} />
          文件保存在本机
        </span>
      ) : (
        <button
          className={ui("journal")}
          onClick={() => show("record")}
          aria-label="查看完整记录"
          title="查看完整记录"
        >
          <History size={16} />
          <span>完整记录</span>
          {count > 0 && <small>{count}</small>}
        </button>
      )}
      {folded && (
        <button className={ui("icon grow")} onClick={fold} aria-label="展开进度">
          <PanelRightOpen size={17} />
        </button>
      )}
    </div>
  );
}
