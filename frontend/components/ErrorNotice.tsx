import { CircleAlert, RefreshCw, RotateCcw, X } from "lucide-react";
import type { Workspace } from "../lib/api";

export type Problem = {
  message: string;
  refresh: boolean;
  code?: string;
  status?: number;
};

export function ErrorNotice({
  problem,
  w,
  busy,
  refresh,
  clear,
  restart,
}: {
  problem: Problem;
  w?: Workspace | null;
  busy: boolean;
  refresh: () => void;
  clear: () => void;
  restart: () => void;
}) {
  return (
    <div className="issue issue-rich" role="alert">
      <CircleAlert />
      <div className="issue-copy">
        <strong>{problem.refresh ? "请先核对最新状态" : "这次操作没有完成"}</strong>
        <p>{problem.message}</p>
        <p className="issue-retain">
          {problem.refresh
            ? "刷新只读取已保存的结果，不会重新提交分析。"
            : w
              ? "可在当前工作区继续处理，已保存的记录仍可查看。"
              : "请核对所选文件的格式和内容，原文件不会被修改。"}
        </p>
        <details className="issue-details">
          <summary>技术详情</summary>
          <dl>
            {problem.code && (
              <>
                <dt>错误代码</dt>
                <dd>
                  <code>{problem.code}</code>
                </dd>
              </>
            )}
            {problem.status ? (
              <>
                <dt>HTTP 状态</dt>
                <dd>{problem.status}</dd>
              </>
            ) : null}
            {w && (
              <>
                <dt>工作区 / 批次</dt>
                <dd>
                  <code>{w.workspace_id}</code> · 第 {w.batch_seq ?? 1} 批 · 修订 {w.revision}
                </dd>
              </>
            )}
          </dl>
        </details>
      </div>
      <div className="issue-actions">
        {problem.refresh && (
          <button onClick={refresh} type="button" className="secondary" disabled={busy}>
            <RefreshCw />
            刷新工作区
          </button>
        )}
        {!w && problem.refresh && (
          <button onClick={restart} className="quiet" type="button">
            <RotateCcw />
            新建核对
          </button>
        )}
        {!problem.refresh && (
          <button type="button" className="icon" onClick={clear} aria-label="关闭错误提示">
            <X />
          </button>
        )}
      </div>
    </div>
  );
}
