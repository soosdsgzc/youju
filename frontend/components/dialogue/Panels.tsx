import { useMemo, useState } from "react";
import {
  ArrowRight,
  ChartNoAxesColumn,
  ChevronRight,
  CirclePlay,
  ClipboardCheck,
  Download,
  FileSpreadsheet,
  Files,
  FileText,
  Flag,
  History,
  ListChecks,
  MessageSquareText,
  RefreshCw,
  Search,
  Table2,
  TextQuote,
} from "lucide-react";
import { ButtonTone } from "../ButtonTone";
import type { Workspace } from "../../lib/api";
import { findings, reportText } from "../../lib/assistant";
import type { Journal } from "../../lib/conversation";
import { current, original, pending, recordKey, states, type View } from "../../lib/review";
import { Pages } from "../Common";
import { Box, CopyText, Highlight, type Panel, type Session, type Show, Sources, ui } from "./shared";
import { RecordList } from "./History";
import { titleFor } from "./Approval";
import { Risk } from "./Responses";

export type Sheet = { name: Panel; ids?: string[] };
const titles: Record<Panel, string> = {
  history: "历史对话",
  record: "执行记录",
  materials: "本批资料",
  table: "原任务表",
  chat: "聊天记录",
  changes: "任务变更",
  risks: "核实风险",
  report: "交接汇报",
  tools: "工作区工具",
  upload: "添加资料",
  evidence: "原话与依据",
};
function RawRecords({ w, table }: { w: Workspace; table: boolean }) {
  const [query, setQuery] = useState("");
  const rows = useMemo(() => (table ? original(w) : w.chats), [table, w]);
  const words = query.trim().split(/\s+/).filter(Boolean);
  const keys = words.map((word) => word.toLowerCase());
  const selected = keys.length
    ? rows.filter((row) => {
        const line = Object.values(row).join(" ").toLowerCase();
        return keys.every((word) => line.includes(word));
      })
    : rows;
  return (
    <>
      <div className={ui("record-search")}>
        <label>
          <Search size={16} />
          <input
            type="search"
            maxLength={80}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            aria-label={table ? "搜索原任务表" : "搜索聊天记录"}
            placeholder={table ? "搜索编号、负责人或任务内容" : "搜索编号、发言人或原话"}
          />
        </label>
        <span role="status">
          {selected.length} / {rows.length} {table ? "项" : "条"}
        </span>
      </div>
      {!selected.length && (
        <div className={ui("record-empty")}>
          没有匹配的{table ? "任务" : "消息"}。
          {!!query && (
            <button className={ui("text accented")} onClick={() => setQuery("")}>
              清除搜索
            </button>
          )}
        </div>
      )}
      <Pages key={query}>
        {selected.map((t) =>
          "工作项" in t ? (
            <article className={ui("table-entry")} key={t.编号}>
              <div>
                <code>
                  <Highlight text={t.编号} terms={words} />
                </code>
                <h3>
                  <Highlight text={t.工作项} terms={words} />
                </h3>
              </div>
              <dl>
                {(["责任人", "截止日", "当前安排", "验收条件"] as const).map((field) => (
                  <div key={field}>
                    <dt>{field}</dt>
                    <dd>
                      <Highlight text={t[field] || "未填写"} terms={words} />
                    </dd>
                  </div>
                ))}
              </dl>
            </article>
          ) : (
            <Sources key={t.编号} w={w} ids={[recordKey(w, t.编号)]} terms={words} />
          ),
        )}
      </Pages>
    </>
  );
}
type Props = {
  s: Session;
  w: Workspace;
  sheet: Sheet;
  show: Show;
  close: () => void;
  exit: () => void;
  choose: (id: string) => void;
  replay: () => void;
  onExport: () => void;
  journal?: Journal;
  running: boolean;
  ask: (q: string) => void;
  continueReview: () => void;
};
export function Panels({
  s,
  w,
  sheet,
  show,
  close,
  exit,
  choose,
  replay,
  onExport,
  journal,
  running,
  ask,
  continueReview,
}: Props) {
  const { name, ids = [] } = sheet;
  const changes = current(w);
  const risks = w.risks.filter((r) => r.origin === "current");
  const report = name === "report" ? reportText(w, findings(w), w.practice) : "";
  const concern = risks.find(
    (r) =>
      r.evidence_ids.some((id) => ids.includes(id)) &&
      /客户|对外|承诺|销售/.test(r.summary + (r.next_action ?? "")),
  );
  const navigate = (view: View, id?: string) => {
    exit();
    s.go(view, undefined, id);
  };
  const tools = [
    ["findings", ListChecks, "全部发现", "按负责人、问题和原话筛选"],
    ["review", ClipboardCheck, "逐字段核对", "拆分、合并建议或关联提醒"],
    ["risks", Flag, "风险提醒", "对照不同说法与跟进建议"],
    ["items", TextQuote, "跟进与线索", "处理待办和待核实事项"],
    ["results", Table2, "结果预览", "逐项查看当前任务和交接说明"],
    ["history", History, "上批记录", "暂缓事项与历史决定"],
    ["files", Files, "本批文件", "检查导入内容、同号更正和格式"],
    ["metrics", ChartNoAxesColumn, "效率统计", "模型耗时、用量和人时对比"],
  ] as const;
  return (
    <Box
      title={titles[name]}
      wide={name === "report" || name === "table"}
      close={close}
      footer={
        name === "report" && (
          <div className={ui("box-end report-actions")}>
            <CopyText text={report}>复制汇报</CopyText>
            <button className={ui("secondary")} onClick={() => navigate("results")}>
              结果预览
            </button>
            <button className={ui("primary")} onClick={w.can_export ? onExport : continueReview}>
              {w.can_export ? (
                <>
                  <Download size={16} />
                  导出文件
                </>
              ) : (
                "继续核对"
              )}
            </button>
          </div>
        )
      }
    >
      {name === "materials" && (
        <>
          {!!w.company_sources?.length && (
            <div className={ui("origins")}>
              <h3>
                {w.company_sources[0].sample ? "试收样例" : "企业资料"} · {w.company_sources[0].project}
              </h3>
              {w.company_sources
                .filter((link) => link.has_tasks || link.batch_seq === w.batch_seq)
                .map((link) => (
                  <p key={link.receipt_id}>
                    {link.name} · {link.reference} ·{" "}
                    {link.has_tasks
                      ? link.has_messages && link.batch_seq === w.batch_seq
                        ? "任务与消息"
                        : "任务表"
                      : "消息"}
                  </p>
                ))}
            </div>
          )}
          <button className={ui("source-go")} onClick={() => show("table")}>
            <FileSpreadsheet size={20} />
            <span>
              {w.files.task_table.name}
              <small>{w.tasks.length} 项任务 · 查看原表</small>
            </span>
            <ChevronRight size={16} />
          </button>
          {w.files.chat && (
            <button className={ui("source-go")} onClick={() => show("chat")}>
              <MessageSquareText size={20} />
              <span>
                {w.files.chat.name}
                <small>
                  {w.chats.length} 条消息 · 文件内重复 {w.chat_duplicate_count} 条 · 已见{" "}
                  {w.seen_duplicate_count} 条
                </small>
              </span>
              <ChevronRight size={16} />
            </button>
          )}
          {w.warnings.map((text, i) => (
            <p className={ui("caution")} key={i}>
              {text}
            </p>
          ))}
          <div className={ui("box-end")}>
            {!running && (
              <button className={ui("secondary")} onClick={() => navigate("files")}>
                查看导入详情
              </button>
            )}
            <button className={ui("primary")} onClick={close}>
              返回对话
            </button>
          </div>
        </>
      )}
      {(name === "table" || name === "chat") && <RawRecords key={name} w={w} table={name === "table"} />}
      {name === "evidence" && (
        <>
          <Sources
            w={w}
            ids={ids}
            terms={["本期依然不做", "本期不做", "请销售纠正", "应该能赶上", "自测通过", "尚未验收"]}
          />
          {!running && w.analysis && (
            <div className={ui("box-end")}>
              <button className={ui("secondary")} onClick={() => show("chat")}>
                完整聊天
              </button>
              {concern && (
                <button
                  className={ui("primary")}
                  onClick={() => ask((concern.task_id ? concern.task_id + "，" : "") + "帮我回复客户")}
                >
                  起草客户回复
                  <ArrowRight size={15} />
                </button>
              )}
            </div>
          )}
        </>
      )}
      {name === "changes" && (
        <>
          {changes.length ? (
            <div className={ui("decision-list")}>
              <Pages>
                {changes.map((d) => (
                  <button className={ui("decision-row")} key={d.id} onClick={() => choose(d.id)}>
                    <span>
                      {titleFor(w, d)}
                      <small>
                        {d.changes
                          .map(
                            (c) =>
                              c.field +
                              " " +
                              c.before +
                              " → " +
                              (d.state === "modified" ? c.after : c.proposed),
                          )
                          .join("，")}
                      </small>
                    </span>
                    <em>{d.state === "pending" ? "待确认" : states[d.state]}</em>
                    <ChevronRight size={16} />
                  </button>
                ))}
              </Pages>
            </div>
          ) : (
            <p>本批没有改表建议。</p>
          )}
          <div className={ui("box-end")}>
            <button className={ui("secondary")} onClick={() => navigate("findings")}>
              查看全部发现
            </button>
            {changes.length > 0 && (
              <button className={ui("primary")} onClick={() => navigate("review", s.active?.id)}>
                逐字段核对
              </button>
            )}
          </div>
        </>
      )}
      {name === "risks" && (
        <>
          {risks.length ? (
            <div className={ui("preview-list")}>
              {risks.map((r) => (
                <article key={r.id}>
                  <Risk risk={r} w={w} show={show} />
                </article>
              ))}
            </div>
          ) : (
            <p>本批没有新增风险提醒，可以查看历史风险和跟进。</p>
          )}
          <div className={ui("box-end")}>
            <button className={ui("secondary")} onClick={() => navigate("risks")}>
              全部风险
            </button>
            <button className={ui("primary")} onClick={() => navigate("items")}>
              跟进与线索
              <ChevronRight size={16} />
            </button>
          </div>
        </>
      )}
      {name === "record" && (
        <>
          <RecordList w={w} journal={journal} show={show} running={running} />
          <div className={ui("box-end")}>
            {w.analysis && (
              <button className={ui("secondary")} onClick={replay}>
                <CirclePlay size={16} />
                回放执行
              </button>
            )}
            {w.analysis ? (
              <button className={ui("primary")} onClick={continueReview}>
                {pending(w).length ? "继续核对" : "查看结果"}
              </button>
            ) : (
              <button className={ui("primary")} onClick={close}>
                返回对话
              </button>
            )}
          </div>
        </>
      )}
      {name === "report" && (
        <>
          <div className={ui("report-stamp")}>
            {w.can_export
              ? "已根据当前决定整理，复制前请核对内容。"
              : "预览草稿 · 待确认的建议尚未写入，处理完才能导出。"}
          </div>
          <article aria-label="汇报正文" className={ui("report-body")}>
            {report.split("\n\n").map((section, index) => {
              const [head, ...lines] = section.split("\n");
              return index === 0 ? (
                <h2 key={index}>{head}</h2>
              ) : (
                <div key={index}>
                  <h3>{head}</h3>
                  {lines.map((line, i) => (
                    <p key={i}>{line}</p>
                  ))}
                </div>
              );
            })}
          </article>
        </>
      )}
      {name === "tools" && (
        <>
          <div className={ui("tool-list")}>
            <button className={ui("option")} onClick={() => show("record")}>
              <History size={19} />
              <span>
                完整记录<small>查看执行时间、追问和后续处理</small>
              </span>
              <ChevronRight size={15} />
            </button>
            {tools
              .filter(([view]) => w.analysis || ["history", "files", "metrics"].includes(view))
              .map(([view, Icon, label, note]) => (
                <button
                  className={ui("option")}
                  key={view}
                  onClick={() => navigate(view)}
                  disabled={!!s.mode}
                >
                  <Icon size={19} />
                  <span>
                    {label}
                    <small>{note}</small>
                  </span>
                  <ChevronRight size={15} />
                </button>
              ))}
            <ButtonTone />
          </div>
          <div className={ui("box-end")}>
            <button
              className={ui("text")}
              disabled={!!s.mode}
              onClick={() => {
                exit();
                s.refresh();
              }}
            >
              <RefreshCw size={14} />
              刷新
            </button>
            {w.analysis && (
              <>
                <button className={ui("secondary")} onClick={() => show("report")}>
                  <FileText size={15} />
                  汇报
                </button>
                <button className={ui("primary")} onClick={onExport} disabled={!!s.mode}>
                  <Download size={16} />
                  导出文件
                </button>
              </>
            )}
          </div>
        </>
      )}
    </Box>
  );
}
