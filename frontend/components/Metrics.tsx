import { useMemo, useState, type ReactNode } from "react";
import { Check, Download, RefreshCw, Save, TriangleAlert } from "lucide-react";
import type { EffortInput, Metrics as MetricsData, Workspace } from "../lib/api";
import { Heading } from "./Common";

const categories = ["整理", "核对", "交接", "追问", "回填", "返工"] as const;
const zero = () => Object.fromEntries(categories.map((c) => [c, 0])) as Record<string, number>;

function fallbackMetrics(w: Workspace): MetricsData {
  const ds = w.decisions.filter((d) => d.origin === "current");
  const counts = w.counts;
  const empty = (batch_id: string, batch_seq: number) => ({
    batch_id,
    batch_seq,
    direct_adopted: counts.confirmed,
    modified: counts.modified,
    rejected: counts.rejected,
    deferred: counts.deferred,
    pending: counts.pending,
    changed_fields: ds
      .filter((d) => d.state === "confirmed" || d.state === "modified")
      .reduce((n, d) => n + d.changes.length, 0),
    file_duplicate_count: w.chat_duplicate_count,
    seen_duplicate_count: w.seen_duplicate_count,
    duplicate_skipped: w.chat_duplicate_count + w.seen_duplicate_count,
    message_count: w.chats.length,
    model_calls: w.analysis && w.analysis.status === "completed" ? 1 : 0,
    retries: w.analysis?.retries ?? 0,
    duration_ms: w.analysis?.duration_ms ?? 0,
    input_tokens: null,
    output_tokens: null,
    cost: w.analysis?.cost ?? null,
    failures: 0,
  });
  const current = empty(w.batch_id, w.batch_seq ?? 1);
  return {
    current_batch: current,
    history_batches: [],
    totals: {
      direct_adopted: current.direct_adopted,
      modified: current.modified,
      rejected: current.rejected,
      deferred: current.deferred,
      changed_fields: current.changed_fields,
      duplicate_skipped: current.duplicate_skipped,
      model_calls: current.model_calls,
      retries: current.retries,
      duration_ms: current.duration_ms,
      failures: current.failures,
      input_tokens: current.input_tokens,
      output_tokens: current.output_tokens,
      cost: current.cost,
    },
    analysis_runs: [],
    effort: [],
  };
}

const money = (cost: number | null | undefined) =>
  typeof cost === "number" ? cost.toFixed(4).replace(/0+$/, "").replace(/\.$/, "") : "";
const seconds = (ms: number) => (ms < 1000 ? `${ms} 毫秒` : `${(ms / 1000).toFixed(1)} 秒`);

const tokens = (n: number | null) => n?.toLocaleString("zh-CN") ?? "—";

function Stat({
  label,
  value,
  unit,
  hint,
  pending,
}: {
  label: string;
  value: ReactNode;
  unit?: string;
  hint: string;
  pending?: boolean;
}) {
  return (
    <div className={pending ? "metric-stat hot" : "metric-stat"}>
      <span>{label}</span>
      <b className={unit ? "quantity" : undefined}>
        {value}
        {unit && <small> {unit}</small>}
      </b>
      <small>{hint}</small>
    </div>
  );
}

export function Metrics({
  w,
  busy,
  error,
  saveEffort,
}: {
  w: Workspace;
  busy: boolean;
  error: ReactNode;
  saveEffort: (effort: EffortInput) => Promise<boolean>;
}) {
  const data = w.metrics ?? fallbackMetrics(w);
  const latestForBatch = [...data.effort].reverse().find((e) => e.batch_id === w.batch_id);
  const [manual, setManual] = useState<Record<string, number>>(() => ({
    ...zero(),
    ...(latestForBatch?.manual_minutes ?? {}),
  }));
  const [tool, setTool] = useState<Record<string, number>>(() => ({
    ...zero(),
    ...(latestForBatch?.tool_minutes ?? {}),
  }));
  const [quality, setQuality] = useState(latestForBatch?.quality_passed ?? false);
  const [qualityNote, setQualityNote] = useState(latestForBatch?.quality_note ?? "");
  const [notes, setNotes] = useState(latestForBatch?.notes ?? "");
  const manualTotal = useMemo(
    () => Math.round(categories.reduce((n, c) => n + (Number(manual[c]) || 0), 0) * 100) / 100,
    [manual],
  );
  const toolTotal = useMemo(
    () => Math.round(categories.reduce((n, c) => n + (Number(tool[c]) || 0), 0) * 100) / 100,
    [tool],
  );
  const net = Math.round((manualTotal - toolTotal) * 100) / 100;
  const cur = data.current_batch;
  const runs = data.analysis_runs ?? [];

  const exportJson = () => {
    const blob = new Blob(
      [JSON.stringify({ workspace: w.workspace_id, batch_id: w.batch_id, metrics: data }, null, 2)],
      {
        type: "application/json",
      },
    );
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `有据增效记录-${w.batch_id}.json`;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  };

  return (
    <div className="metrics-view">
      <Heading
        eyebrow={
          <>
            <span>真实增效与模型成本</span>
            <b>第 {cur.batch_seq} 批</b>
          </>
        }
        title="这一批省了多少，有账可查"
        sub="按批记录模型调用、失败、重复跳过与人工处理。未返回的费用留空，质量达标后才计算净节时。"
        tools={
          <button
            className="secondary metric-download"
            type="button"
            aria-label="下载本工作区记录"
            onClick={exportJson}
          >
            <Download />
            <span>
              下载<span className="work-area">本工作区</span>记录
            </span>
          </button>
        }
      />
      <section className="metric-ledger" aria-label="本批结果与成本">
        <div className="metric-hero">
          <div>
            <span>已生效决定</span>
            <b className="quantity">
              {cur.direct_adopted + cur.modified}
              <small> 条决定 · 更新 {cur.changed_fields} 个字段</small>
            </b>
            <p>
              <span>直接采纳 {cur.direct_adopted}</span>
              <span>人工修改 {cur.modified}</span>
              <span>否决 {cur.rejected}</span>
              <span>暂缓 {cur.deferred}</span>
            </p>
          </div>
          <div>
            <span>模型调用与耗时</span>
            <b className="quantity">
              {cur.model_calls}
              <small> 次 · {seconds(cur.duration_ms)}</small>
            </b>
            <p>
              <span>重试 {cur.retries} 次</span>
              <span className={cur.failures ? "amber" : undefined}>失败 {cur.failures} 次</span>
              <span>{cur.cost === null ? "费用未返回" : `费用 ${money(cur.cost)}`}</span>
            </p>
          </div>
        </div>
        <div className="metric-grid">
          <Stat label="核对消息" value={cur.message_count} unit="条" hint="本批聊天记录" />
          <Stat
            label="待处理决定"
            value={cur.pending}
            unit="条"
            hint={cur.pending ? "逐条核对后导出" : "本批已处理"}
            pending={cur.pending > 0}
          />
          <Stat
            label="重复跳过"
            value={cur.duplicate_skipped}
            unit="条"
            hint={`文件内 ${cur.file_duplicate_count} · 历史 ${cur.seen_duplicate_count}`}
          />
          <Stat
            label="Token 用量"
            value={
              <>
                {tokens(cur.input_tokens)} <wbr />/ {tokens(cur.output_tokens)}
              </>
            }
            hint="输入 / 输出"
          />
        </div>
      </section>

      <section className="metric-section" aria-label="失败与运行记录">
        <div className="metric-section-head">
          <h2>模型运行记录 · {runs.length}</h2>
          <span className="muted">
            {runs.length > 8 && "最近 8 次，完整记录可下载。"}失败不改变修订号，也不会自动重试收费。
          </span>
        </div>
        {runs.length ? (
          <table className="run-list" aria-label="模型运行记录">
            <thead>
              <tr>
                <th scope="col">状态</th>
                <th scope="col">批次与时间</th>
                <th scope="col">调用 / 重试</th>
                <th scope="col">耗时</th>
                <th scope="col">输入 / 输出</th>
                <th scope="col">费用</th>
              </tr>
            </thead>
            <tbody>
              {[...runs]
                .reverse()
                .slice(0, 8)
                .map((r) => (
                  <tr className={r.status} key={r.id}>
                    <td data-title="状态">
                      <span className="run-status">
                        {r.status === "success" ? <Check /> : <TriangleAlert />}
                        {r.status === "success" ? "成功" : "失败"}
                      </span>
                      {r.status === "failed" && <code>{r.error_code || "未知"}</code>}
                    </td>
                    <td data-title="批次与时间">
                      第 {r.batch_seq} 批 ·{" "}
                      <time dateTime={r.timestamp}>{r.timestamp.replace("T", " ").slice(0, 19)}</time>
                    </td>
                    <td data-title="调用 / 重试">
                      {r.calls} 次 / {r.retries} 次
                    </td>
                    <td data-title="耗时">{seconds(r.duration_ms)}</td>
                    <td data-title="输入 / 输出">
                      {tokens(r.input_tokens)} / {tokens(r.output_tokens)}
                    </td>
                    <td data-title="费用">{r.cost === null ? "—" : money(r.cost)}</td>
                  </tr>
                ))}
            </tbody>
          </table>
        ) : (
          <p className="notes">本工作区还没有模型运行记录。</p>
        )}
        {cur.failures > 0 && (
          <p className="metric-warning">
            <RefreshCw />{" "}
            失败尝试已记录。可以直接重试分析，或按错误提示先刷新工作区。已确认的决定和草稿不会被覆盖。
          </p>
        )}
      </section>

      {data.history_batches.length > 0 && (
        <section className="metric-section" aria-label="历史批次">
          <div className="metric-section-head">
            <h2>按批汇总 · {data.history_batches.length + 1} 批</h2>
            <span className="muted">继续下一批时自动归档上一批。未知费用留空。</span>
          </div>
          <div className="sheet batch-table" tabIndex={0} aria-label="按批增效记录">
            <table>
              <thead>
                <tr>
                  <th>批次</th>
                  <th>直接采纳</th>
                  <th>人工修改</th>
                  <th>否决/暂缓</th>
                  <th>重复跳过</th>
                  <th>调用/重试</th>
                  <th>耗时</th>
                  <th>费用</th>
                  <th>失败</th>
                </tr>
              </thead>
              <tbody>
                {[...data.history_batches, cur].map((b) => (
                  <tr key={b.batch_id + (b.continued_at ?? "current")}>
                    <td data-title="批次">
                      第 {b.batch_seq} 批 {b.batch_id === w.batch_id ? "（当前）" : ""}
                    </td>
                    <td data-title="直接采纳">{b.direct_adopted}</td>
                    <td data-title="人工修改">{b.modified}</td>
                    <td data-title="否决/暂缓">{b.rejected + b.deferred}</td>
                    <td data-title="重复跳过">{b.duplicate_skipped}</td>
                    <td data-title="调用/重试">
                      {b.model_calls}/{b.retries}
                    </td>
                    <td data-title="耗时">{seconds(b.duration_ms)}</td>
                    <td data-title="费用">{b.cost === null ? "—" : money(b.cost)}</td>
                    <td data-title="失败">{b.failures}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="muted metric-total">
            合计：直接采纳 {data.totals.direct_adopted} · 人工修改 {data.totals.modified} · 重复跳过{" "}
            {data.totals.duplicate_skipped} · 模型调用 {data.totals.model_calls} 次（重试{" "}
            {data.totals.retries}）· 失败 {data.totals.failures} 次 · 费用{" "}
            {data.totals.cost === null ? "未知（留空）" : money(data.totals.cost)}
          </p>
        </section>
      )}

      <section className="metric-section effort-section" aria-label="人时对比">
        <div className="metric-section-head">
          <h2>手工与工具用时对比</h2>
          <span className="muted">各环节按人分钟填写，质量达标后才计算净节时。</span>
        </div>
        <div className="effort-grid">
          <div className="effort-head">
            <span>环节</span>
            <span>手工方式（人分钟）</span>
            <span>工具方式（人分钟）</span>
            <span>节省</span>
          </div>
          {categories.map((c) => {
            const saved = Math.round(((Number(manual[c]) || 0) - (Number(tool[c]) || 0)) * 100) / 100;
            return (
              <div className="effort-row" key={c}>
                <b>{c}</b>
                <input
                  type="number"
                  min={0}
                  step={0.5}
                  disabled={busy}
                  aria-label={c + " 手工人分钟"}
                  value={manual[c]}
                  onChange={(e) => setManual({ ...manual, [c]: Math.max(0, Number(e.target.value) || 0) })}
                />
                <input
                  type="number"
                  min={0}
                  step={0.5}
                  disabled={busy}
                  aria-label={c + " 工具人分钟"}
                  value={tool[c]}
                  onChange={(e) => setTool({ ...tool, [c]: Math.max(0, Number(e.target.value) || 0) })}
                />
                <span className={saved >= 0 ? "green" : "amber"}>
                  {saved >= 0 ? "省 " : "多花 "}
                  {Math.abs(saved)} 分钟
                </span>
              </div>
            );
          })}
          <div className="effort-total">
            <b>合计</b>
            <span>{manualTotal} 分钟</span>
            <span>{toolTotal} 分钟</span>
            <strong className={quality ? (net >= 0 ? "green" : "amber") : "muted"}>
              {quality ? `${net >= 0 ? "净省 " : "净多花 "}${Math.abs(net)} 分钟` : "待质量达标"}
            </strong>
          </div>
        </div>
        <div className="quality-gate">
          <label className="check">
            <input
              type="checkbox"
              checked={quality}
              disabled={busy}
              onChange={(e) => setQuality(e.target.checked)}
            />
            质量已达标，手工和工具两种产出都通过了《验收预案》的质量标准
          </label>
          <div className="quality-result">
            {quality ? (
              <>
                <span>质量达标后净节时</span>
                <b className={net >= 0 ? "green" : "amber"}>
                  {net >= 0 ? "+" : ""}
                  {net} 人分钟
                </b>
                <small>
                  {(net / 60).toFixed(2)} 小时 · 手工 {manualTotal} − 工具 {toolTotal}
                </small>
              </>
            ) : (
              <>
                <span>净节时</span>
                <b className="muted">暂不计算</b>
                <small>先完成质量达标确认，避免把低质量产出算成省时</small>
              </>
            )}
          </div>
        </div>
        <label className="entry">
          质量说明（可选）
          <textarea
            rows={2}
            disabled={busy}
            value={qualityNote}
            placeholder="例如：五项成功指标均通过抽查；无虚构引用；手工错误率与工具一致"
            onChange={(e) => setQualityNote(e.target.value)}
          />
        </label>
        <label className="entry">
          备注（可选）
          <input
            type="text"
            disabled={busy}
            value={notes}
            placeholder="例如：本次由 2 位同事各记录一遍，取平均"
            onChange={(e) => setNotes(e.target.value)}
          />
        </label>
        {error}
        <div className="effort-actions">
          <button
            className="primary"
            type="button"
            disabled={busy}
            onClick={() =>
              saveEffort({
                quality_passed: quality,
                quality_note: qualityNote.trim(),
                manual_minutes: manual,
                tool_minutes: tool,
                notes: notes.trim(),
              })
            }
          >
            <Save />
            {busy ? "正在保存" : "保存本次人时对比"}
          </button>
          <span className="muted">不会改动任务表或触发模型调用。</span>
        </div>
        {data.effort.length > 0 && (
          <details className="fold saved-efforts">
            <summary>已保存的人时记录 · {data.effort.length}</summary>
            {[...data.effort].reverse().map((e) => (
              <div className="effort-saved-row" key={e.id}>
                <span>
                  第 {e.batch_seq} 批 · {e.saved_at.slice(0, 19).replace("T", " ")}
                </span>
                <span>
                  手工 {e.manual_total} · 工具 {e.tool_total} 人分钟
                </span>
                <b className={e.net_saved === null ? "muted" : e.net_saved >= 0 ? "green" : "amber"}>
                  {e.net_saved === null ? "质量未达标，未计算净节时" : `净省 ${e.net_saved} 分钟`}
                </b>
                {e.quality_note && <small>{e.quality_note}</small>}
              </div>
            ))}
          </details>
        )}
      </section>
    </div>
  );
}
