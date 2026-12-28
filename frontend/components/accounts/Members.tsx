import { useEffect, useState, type FormEvent } from "react";
import { CircleCheck, LoaderCircle, RefreshCw, Search, ShieldCheck, UserPlus, X } from "lucide-react";
import { accounts, type Access, type Directory, type Member } from "../../lib/accounts";
import { ApiError } from "../../lib/api";
import { Box, ui } from "../dialogue/shared";
import { checkPassword, NewIdentity, NewPassword, useAccount } from "./SessionGate";
import css from "./portal.module.css";

type Editor = { kind: "create" } | { kind: "access" | "switch" | "reset"; member: Member };
const initial: Access = { sources: [], batches: [], can_analyze: false };
const toggle = (list: string[], id: string) =>
  list.includes(id) ? list.filter((v) => v !== id) : [...list, id];
const summary = (a: Access) =>
  [
    a.sources.length ? a.sources.length + " 个来源" : "",
    a.batches.length ? a.batches.length + " 个批次" : "",
  ]
    .filter(Boolean)
    .join("、") || "未授权资料";
const failure = (error: unknown) => (error instanceof ApiError ? error.message : "操作失败，请稍后再试。");
const matches = (value: string, q: string) => value.toLowerCase().includes(q.trim().toLowerCase());

function Grants({
  data,
  value,
  onChange,
}: {
  data: Directory;
  value: Access;
  onChange: (a: Access) => void;
}) {
  const [group, setGroup] = useState<"sources" | "batches">("batches");
  const [query, setQuery] = useState("");
  const names = new Map(data.sources.map((s) => [s.source_id, s.name]));
  const sources = data.sources.filter((s) => matches(s.name, query));
  const batches = data.batches.filter((b) =>
    matches([names.get(b.source_id), b.project, b.batch_id].join(" "), query),
  );
  const all = group === "sources";
  const mode = (to: typeof group) => {
    setGroup(to);
    setQuery("");
  };
  function source(id: string) {
    const selected = toggle(value.sources, id);
    const covered = new Set(
      data.batches.filter((b) => selected.includes(b.source_id)).map((b) => b.receipt_id),
    );
    onChange({ ...value, sources: selected, batches: value.batches.filter((b) => !covered.has(b)) });
  }
  return (
    <div className={css.grants}>
      <div className={css.legend}>
        <b>企业资料权限</b>
        <span>{summary(value)}</span>
        {!!(value.sources.length + value.batches.length) && (
          <button
            type="button"
            className={ui("text")}
            onClick={() => onChange({ ...value, sources: [], batches: [] })}
          >
            全部清除
          </button>
        )}
      </div>
      {data.sources.length === 0 ? (
        <p className={css.help}>尚未接入来源。可以先开通账号，收到企业资料后再分配权限。</p>
      ) : (
        <>
          <div className={css.scope}>
            <div className={css.tabs} role="group" aria-label="授权方式">
              <button type="button" aria-pressed={!all} onClick={() => mode("batches")}>
                指定批次
              </button>
              <button type="button" aria-pressed={all} onClick={() => mode("sources")}>
                整个来源
              </button>
            </div>
            <label className={css.search}>
              <Search />
              <input
                type="search"
                value={query}
                onKeyDown={(e) => {
                  if (e.key === "Enter") e.preventDefault();
                }}
                placeholder={all ? "搜索来源" : "搜索项目、批次或来源"}
                aria-label="搜索授权资料"
                onChange={(e) => setQuery(e.target.value)}
              />
            </label>
          </div>
          <p className={css.help}>
            {all
              ? "勾选后，该来源现在和以后收到的所有批次都将开放给此成员。"
              : "仅授权选中的批次。已授权整个来源时，该来源下的批次自动选中。"}
          </p>
          <div className={css.choices}>
            {all
              ? sources.map((s) => (
                  <label key={s.source_id}>
                    <input
                      type="checkbox"
                      checked={value.sources.includes(s.source_id)}
                      onChange={() => source(s.source_id)}
                    />
                    <span>
                      <b>{s.name}</b>
                      {!s.enabled && <small>已暂停接收，仍可授权历史资料</small>}
                    </span>
                  </label>
                ))
              : batches.map((b) => {
                  const covered = value.sources.includes(b.source_id);
                  return (
                    <label key={b.receipt_id}>
                      <input
                        type="checkbox"
                        disabled={covered}
                        checked={covered || value.batches.includes(b.receipt_id)}
                        onChange={() =>
                          onChange({ ...value, batches: toggle(value.batches, b.receipt_id) })
                        }
                      />
                      <span>
                        <b>
                          {b.project}
                          {b.sample ? " · 试收" : ""}
                        </b>
                        <small>
                          {names.get(b.source_id)} · {b.batch_id} · {b.task_count} 项任务 /{" "}
                          {b.message_count} 条消息{covered ? " · 整个来源已授权" : ""}
                        </small>
                      </span>
                    </label>
                  );
                })}
            {!(all ? sources : batches).length && (
              <p className={css.help}>{query ? "没有匹配的资料。" : "尚未收到批次，收到后可单独授权。"}</p>
            )}
          </div>
        </>
      )}
      <label className={css.aiCheck}>
        <input
          type="checkbox"
          checked={value.can_analyze}
          onChange={(e) => onChange({ ...value, can_analyze: e.target.checked })}
        />
        <span>
          <b>允许调用 AI 分析</b>
          <small>分析会将必要内容交给已配置的模型并按用量计费。涉及企业资料时，成员仍需逐次确认。</small>
        </span>
      </label>
    </div>
  );
}

function MemberEditor({
  editor,
  data,
  close,
  saved,
}: {
  editor: Editor;
  data: Directory;
  close: () => void;
  saved: (m: Member, note: string) => void;
}) {
  const m = editor.kind === "create" ? undefined : editor.member;
  const [access, setAccess] = useState(m?.access || initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const create = editor.kind === "create";
  const switching = editor.kind === "switch";
  const resetting = editor.kind === "reset";
  const title = create
    ? "添加成员"
    : switching
      ? m?.enabled
        ? "停用账号"
        : "启用账号"
      : resetting
        ? "重置密码"
        : "编辑权限";
  const description =
    create || resetting
      ? "请通过安全渠道将临时密码交给本人。24 小时内有效，首次登录须更换。"
      : switching
        ? m?.enabled
          ? "立即退出该成员的全部登录，保留其个人记录和资料权限。启用后可重新登录。"
          : "恢复账号及原有资料权限。该成员需要重新登录。"
        : "修改后成员需要重新登录。撤回授权会隐藏关联的整段对话，已导出的文件无法收回。";
  async function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (busy) return;
    setError("");
    setBusy(true);
    const fields = new FormData(e.currentTarget);
    try {
      if (!m) {
        const name = String(fields.get("displayName") || "").trim();
        if (!name) throw new ApiError("请填写成员姓名。");
        const added = await accounts.create(
          name,
          String(fields.get("username") || "").trim(),
          checkPassword(fields),
          access,
        );
        saved(added, "已开通 " + added.name + " 的账号。请将登录名和临时密码安全地交给本人。");
      } else if (switching) {
        saved(await accounts.switch(m), (m.enabled ? "已停用" : "已启用") + m.name + " 的账号。");
      } else if (resetting) {
        saved(
          await accounts.reset(m, checkPassword(fields)),
          "已重置临时密码，" + m.name + " 需要重新登录。",
        );
      } else {
        saved(await accounts.update(m, access), "已更新 " + m.name + " 的权限，请该成员重新登录。");
      }
    } catch (e) {
      setError(failure(e));
    } finally {
      setBusy(false);
    }
  }
  const unchanged =
    editor.kind === "access" &&
    m &&
    m.access.can_analyze === access.can_analyze &&
    (["batches", "sources"] as const).every(
      (k) => m.access[k].length === access[k].length && m.access[k].every((id) => access[k].includes(id)),
    );
  return (
    <Box
      title={title}
      close={() => {
        if (!busy) close();
      }}
      wide={!switching && !resetting}
      footer={
        <div className={css.editorFooter}>
          {error && (
            <div role="alert" className={css.error}>
              {error}
            </div>
          )}
          <div className={css.buttons}>
            <button type="button" className={ui("secondary")} onClick={close} disabled={busy}>
              取消
            </button>
            <button
              className={ui("primary") + " " + (switching && m?.enabled ? css.stop : "")}
              type="submit"
              form="edit-member"
              disabled={busy || !!unchanged}
            >
              {busy
                ? "正在保存"
                : create
                  ? "开通账号"
                  : resetting
                    ? "确认重置"
                    : switching
                      ? m?.enabled
                        ? "确认停用"
                        : "确认启用"
                      : "保存权限"}
            </button>
          </div>
        </div>
      }
    >
      <form id="edit-member" className={css.editor} onSubmit={save} autoComplete="off">
        {m && (
          <div className={css.profileRow}>
            <span className={css.portrait}>{Array.from(m.name)[0]}</span>
            <b>{m.name}</b>
            <small>@{m.username}</small>
          </div>
        )}
        {create && (
          <div className={css.fields}>
            <NewIdentity temporary />
          </div>
        )}
        {(create || resetting) && (
          <div className={css.fields}>
            <NewPassword label="临时密码" />
          </div>
        )}
        <p className={css.help}>{description}</p>
        {(create || editor.kind === "access") && <Grants data={data} value={access} onChange={setAccess} />}
      </form>
    </Box>
  );
}

export function Members() {
  const account = useAccount();
  const [data, setData] = useState<Directory>();
  const [editor, setEditor] = useState<Editor>();
  const [query, setQuery] = useState("");
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(true);
  const [reload, setReload] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    accounts
      .directory(controller.signal)
      .then((value) => {
        if (!controller.signal.aborted) setData(value);
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(failure(e));
      })
      .finally(() => {
        if (!controller.signal.aborted) setBusy(false);
      });
    return () => controller.abort();
  }, [reload]);
  if (!account || account.user.role !== "admin") return null;
  const admin = account.user;
  const show = (m: { name: string; username: string }) => matches(m.name + " " + m.username, query);
  const members = data?.members.filter(show) || [];
  function refresh() {
    setNote("");
    setError("");
    setBusy(true);
    setReload((r) => r + 1);
  }
  function saved(m: Member, message: string) {
    if (!data) return;
    const updated = data.members.some((user) => user.id === m.id)
      ? data.members.map((user) => (user.id === m.id ? m : user))
      : [m, ...data.members];
    setData({ ...data, members: updated });
    setQuery("");
    setNote(message);
    setEditor(undefined);
  }
  return (
    <div aria-busy={busy} className={css.members}>
      <div className={css.commands}>
        <label className={css.search}>
          <Search />
          <input
            type="search"
            aria-label="搜索成员"
            placeholder="搜索姓名或登录名"
            value={query}
            maxLength={80}
            onChange={(e) => setQuery(e.target.value)}
          />
        </label>
        <button
          aria-label="刷新成员列表"
          title="刷新成员列表"
          className={ui("icon")}
          disabled={busy}
          onClick={refresh}
        >
          <RefreshCw className={busy ? "spin" : ""} />
        </button>
        <button
          className={ui("primary")}
          disabled={!data || busy}
          onClick={() => setEditor({ kind: "create" })}
        >
          <UserPlus />
          添加成员
        </button>
      </div>
      {error && (
        <div role="alert" className={css.error}>
          {error}
          <button className={ui("text")} onClick={refresh}>
            重试
          </button>
        </div>
      )}
      {note && (
        <div className={css.note} role="status">
          <CircleCheck />
          <span>{note}</span>
          <button className={ui("icon")} onClick={() => setNote("")} aria-label="关闭提示">
            <X />
          </button>
        </div>
      )}
      {!data && busy && (
        <p role="status" className={css.wait}>
          <LoaderCircle className="spin" />
          正在读取成员
        </p>
      )}
      {data && (
        <>
          <div className={css.table} role="table" aria-label="团队账号">
            <div className={css.head} role="row">
              {["成员", "账号状态", "企业资料", "AI 分析", "操作"].map((h) => (
                <span role="columnheader" key={h}>
                  {h}
                </span>
              ))}
            </div>
            {show(admin) && (
              <div className={css.row} role="row">
                <div role="cell" className={css.person}>
                  <span className={css.portrait}>{Array.from(admin.name)[0]}</span>
                  <span>
                    <b>
                      {admin.name} <em>你</em>
                    </b>
                    <small>@{admin.username}</small>
                  </span>
                </div>
                <span role="cell" className={css.status} data-status="active">
                  使用中
                </span>
                <span role="cell" className={css.scopeCell}>
                  全部来源和批次
                </span>
                <span role="cell" className={css.aiCell}>
                  已开通
                </span>
                <span role="cell" className={css.owner}>
                  <ShieldCheck />
                  管理员
                </span>
              </div>
            )}
            {members.map((m) => {
              const state = !m.enabled
                ? "已停用"
                : m.temporary_expired
                  ? "临时密码过期"
                  : m.must_change
                    ? "待改密"
                    : "已启用";
              return (
                <div role="row" className={css.row} key={m.id}>
                  <div role="cell" className={css.person}>
                    <span className={css.portrait}>{Array.from(m.name)[0]}</span>
                    <span>
                      <b>{m.name}</b>
                      <small>@{m.username}</small>
                    </span>
                  </div>
                  <span
                    role="cell"
                    className={css.status}
                    title={
                      m.last_login
                        ? "最近登录 " + new Date(m.last_login * 1000).toLocaleString("zh-CN")
                        : "尚未登录"
                    }
                    data-status={!m.enabled ? "off" : m.must_change ? "pending" : "active"}
                  >
                    {state}
                  </span>
                  <span role="cell" className={css.scopeCell}>
                    {summary(m.access)}
                  </span>
                  <span role="cell" className={css.aiCell}>
                    {m.access.can_analyze ? "已开通" : "未开通"}
                  </span>
                  <div role="cell" className={css.operations}>
                    <button onClick={() => setEditor({ kind: "access", member: m })} disabled={busy}>
                      编辑权限
                    </button>
                    <button onClick={() => setEditor({ kind: "reset", member: m })} disabled={busy}>
                      重置密码
                    </button>
                    <button
                      onClick={() => setEditor({ kind: "switch", member: m })}
                      disabled={busy}
                      data-stop={m.enabled}
                    >
                      {m.enabled ? "停用" : "启用"}
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
          {!show(admin) && !members.length ? (
            <div className={css.wait}>
              没有匹配到成员。
              <button className={ui("text")} onClick={() => setQuery("")}>
                清除搜索
              </button>
            </div>
          ) : !data.members.length && !query ? (
            <div className={css.empty}>
              <h3>还没有团队成员</h3>
              <p>添加成员后，可以按批次分配企业资料。每个人的对话和核对结果独立保存。</p>
              <button className={ui("secondary")} onClick={() => setEditor({ kind: "create" })}>
                <UserPlus />
                开通首个成员账号
              </button>
            </div>
          ) : (
            <div className={css.foot}>
              {data.members.length + 1} 个账号 · {data.members.filter((m) => !m.enabled).length} 个已停用
            </div>
          )}
          {editor && (
            <MemberEditor editor={editor} data={data} close={() => setEditor(undefined)} saved={saved} />
          )}
        </>
      )}
    </div>
  );
}
