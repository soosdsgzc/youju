import { useEffect, useRef, useState } from "react";
import { LoaderCircle, Search, ShieldCheck } from "lucide-react";
import { accounts, type Viewer } from "../../lib/accounts";
import { ApiError } from "../../lib/api";
import type { Delivery } from "../../lib/connections";
import { Box, ui } from "../dialogue/shared";
import css from "./batch.module.css";

const message = (error: unknown) =>
  error instanceof ApiError ? error.message : "暂时无法连接管理台，请稍后重试。";

export function BatchAccess({
  batch,
  close,
  saved,
}: {
  batch: Delivery;
  close: () => void;
  saved: (message: string) => void;
}) {
  const [people, setPeople] = useState<Viewer[]>();
  const [edits, setEdits] = useState(new Set<string>());
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState(false);
  const [issue, setIssue] = useState("");
  const [stale, setStale] = useState(false);
  const [busy, setBusy] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const saving = useRef(false);
  useEffect(() => {
    const controller = new AbortController();
    accounts
      .batchAccess(batch.receipt_id, [], controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) setPeople(data.members);
      })
      .catch((error) => {
        if (!controller.signal.aborted) setIssue(message(error));
      });
    return () => controller.abort();
  }, [batch.receipt_id, attempt]);

  const members = people ?? [];
  const checked = (m: Viewer) => (m.via !== "none") !== edits.has(m.id);
  const granting = members.filter((m) => edits.has(m.id) && m.via === "none");
  const revoking = members.filter((m) => edits.has(m.id) && m.via === "batch");
  const changeText = [
    granting.length ? "新增 " + granting.length + " 人" : "",
    revoking.length ? "撤回 " + revoking.length + " 人" : "",
  ]
    .filter(Boolean)
    .join(" · ");
  const canRead = members.filter((m) => m.enabled && checked(m)).length;
  const shown = members.filter(
    (m) =>
      (!selected || checked(m)) &&
      (m.name + " @" + m.username).toLowerCase().includes(query.trim().toLowerCase()),
  );
  function retry() {
    setIssue("");
    setStale(false);
    setEdits(new Set());
    setPeople(undefined);
    setAttempt((n) => n + 1);
  }
  async function save() {
    if (saving.current || !edits.size || stale) return;
    saving.current = true;
    setBusy(true);
    setIssue("");
    try {
      const changes = members
        .filter((m) => edits.has(m.id))
        .map((m) => ({
          id: m.id,
          version: m.version,
          allow: checked(m),
        }));
      await accounts.batchAccess(batch.receipt_id, changes);
      saved(
        "「" +
          batch.project +
          "」" +
          batch.batch_id +
          " 已更新权限，" +
          changeText +
          "。变更的成员需重新登录。",
      );
    } catch (error) {
      // A lost response is ambiguous. Refresh the audience instead of resubmitting.
      const uncertain = !(error instanceof ApiError) || !error.status || error.status >= 500;
      setStale(uncertain || (error instanceof ApiError && error.status === 409));
      setIssue(uncertain ? "未能确认保存结果。请重新读取名单，再核对权限。" : message(error));
    } finally {
      saving.current = false;
      setBusy(false);
    }
  }
  return (
    <Box
      title="谁可以查看这批资料"
      close={busy ? () => {} : close}
      footer={
        <div className={css.footer}>
          {issue && (
            <div role="alert" className={css.issue}>
              <span>{issue}</span>
              {(!people || stale) && (
                <button className={ui("text")} onClick={retry}>
                  重新读取
                </button>
              )}
            </div>
          )}
          {edits.size > 0 && !stale && (
            <div className={css.confirm} role="status">
              <b>{changeText}</b>
              <p>
                变更的成员需重新登录。
                {revoking.length > 0 && "撤回后会隐藏关联对话，已导出的文件无法收回。"}
              </p>
            </div>
          )}
          <div className={css.actions}>
            <button className={ui("secondary")} onClick={close} disabled={busy}>
              {people?.length ? "取消" : "关闭名单"}
            </button>
            {!!people?.length && (
              <button className={ui("primary")} onClick={save} disabled={busy || !edits.size || stale}>
                {busy ? "正在保存" : "保存权限"}
              </button>
            )}
          </div>
        </div>
      }
    >
      <div className={css.body}>
        <div className={css.about}>
          <strong>
            {batch.project}
            {batch.sample && " · 试收"}
          </strong>
          <span>
            {batch.name} · {batch.batch_id}
          </span>
        </div>
        {!people && !issue && (
          <div className={css.empty} role="status">
            <LoaderCircle className="spin" /> 正在读取成员
          </div>
        )}
        {people && !people.length && (
          <p className={css.empty}>还没有成员。请先到「管理台 → 添加成员」开通账号。</p>
        )}
        {!!people?.length && (
          <>
            <p className={css.help}>管理员始终可见。这里仅修改本批资料的查看权限，不会开通 AI 分析。</p>
            <div className={css.searchRow}>
              <label className={css.search}>
                <Search size={16} />
                <input
                  type="search"
                  value={query}
                  aria-label="查找成员"
                  placeholder="搜索姓名或登录名"
                  onChange={(e) => setQuery(e.target.value)}
                />
              </label>
              <button type="button" aria-pressed={selected} onClick={() => setSelected(!selected)}>
                只看已选
              </button>
            </div>
            <div className={css.cap}>
              <b>团队成员</b>
              <span>
                {edits.size ? "保存后 " : ""}
                {canRead} 人可查看
              </span>
            </div>
            <ul className={css.people}>
              {shown.map((m) => {
                const inherited = m.via === "source";
                const locked = inherited || (!m.enabled && m.via === "none");
                const state = !m.enabled
                  ? "已停用"
                  : inherited
                    ? "来自整个来源"
                    : edits.has(m.id)
                      ? checked(m)
                        ? "待新增"
                        : "待撤回"
                      : checked(m)
                        ? "已授权"
                        : "";
                return (
                  <li key={m.id}>
                    <label data-locked={locked}>
                      <input
                        type="checkbox"
                        checked={checked(m)}
                        disabled={locked || busy || stale}
                        onChange={() =>
                          setEdits((current) => {
                            const next = new Set(current);
                            if (next.has(m.id)) next.delete(m.id);
                            else next.add(m.id);
                            return next;
                          })
                        }
                      />
                      <span className={css.avatar} aria-hidden="true">
                        {Array.from(m.name)[0]}
                      </span>
                      <span className={css.person}>
                        <b>{m.name}</b>
                        <small>@{m.username}</small>
                      </span>
                      <span className={css.state} data-changed={edits.has(m.id)}>
                        {state}
                      </span>
                    </label>
                  </li>
                );
              })}
            </ul>
            {!shown.length && (
              <p className={css.empty}>{query ? "没有符合条件的成员。" : "还没有选中成员。"}</p>
            )}
            {members.some((m) => m.via === "source") && (
              <div className={css.extra}>
                <ShieldCheck size={15} />
                整来源权限请到「管理台 → 编辑权限」调整。
              </div>
            )}
          </>
        )}
      </div>
    </Box>
  );
}
