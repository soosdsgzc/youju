"use client";

import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import { ArrowRight, LoaderCircle, ShieldCheck, WifiOff } from "lucide-react";
import {
  accounts,
  nameHint,
  passwordHint,
  usernamePattern,
  type AuthState,
  type User,
} from "../../lib/accounts";
import { ApiError, bindVisit } from "../../lib/api";
import { ui } from "../dialogue/shared";
import { useButtonTone } from "../ButtonTone";
import css from "./accounts.module.css";

type Identity = { user: User; logout: () => Promise<void>; changePassword: () => void };
const Account = createContext<Identity | null>(null);
export const useAccount = () => useContext(Account);

export function Brand() {
  return (
    <div className={ui("brand")}>
      <span className={ui("word-logo")} role="img" aria-label="NOEMA" />
      <b>有据</b>
    </div>
  );
}

export function NewIdentity({ temporary = false }: { temporary?: boolean }) {
  return (
    <>
      <label className={css.field}>
        {temporary ? "成员姓名" : "你的姓名"}
        <input
          name="displayName"
          autoComplete={temporary ? "off" : "name"}
          placeholder={temporary ? "成员姓名" : "工作台中的显示名称"}
          required
          maxLength={32}
        />
      </label>
      <label className={css.field}>
        登录名
        <input
          name="username"
          autoCapitalize="none"
          spellCheck={false}
          autoComplete={temporary ? "off" : "username"}
          required
          pattern={usernamePattern}
          title={nameHint}
          minLength={3}
          maxLength={40}
          placeholder="使用英文字母或数字，如 lin.chen"
        />
      </label>
    </>
  );
}

export function NewPassword({ label }: { label: string }) {
  return (
    <>
      <label className={css.field}>
        {label}
        <input
          name="password"
          type="password"
          required
          minLength={12}
          maxLength={128}
          autoComplete="new-password"
          placeholder="至少 12 个字符"
          aria-describedby="password-hint"
        />
        <small id="password-hint">{passwordHint}</small>
      </label>
      <label className={css.field}>
        确认密码
        <input
          name="repeat"
          type="password"
          required
          minLength={12}
          maxLength={128}
          autoComplete="new-password"
          placeholder="再输入一次密码"
        />
      </label>
    </>
  );
}

export function checkPassword(data: FormData) {
  const value = String(data.get("password") || "");
  if (value !== data.get("repeat")) throw new ApiError("两次输入的密码不一致。");
  if (value.trim().length < 12 || new Set(value).size < 4)
    throw new ApiError("请设置 " + passwordHint + " 的密码。");
  return value;
}

function SignIn({
  state,
  submit,
  logout,
  cancel,
  notice,
  pending,
  error,
}: {
  state: AuthState;
  submit: (action: () => Promise<AuthState>) => Promise<void>;
  logout: () => Promise<void>;
  cancel: () => void;
  notice: string;
  pending: boolean;
  error: string;
}) {
  const setup = state.setup_required;
  const user = state.user;
  const first = user?.must_change;
  const title = setup ? "创建首位管理员" : first ? "设置个人密码" : user ? "修改密码" : "登录有据";
  const description = setup
    ? "用这个账号管理成员与企业资料。原有的工作区和历史对话只有你能查看。"
    : first
      ? "首次登录，请先将管理员提供的临时密码换成自己的密码。"
      : user
        ? "修改后，其他浏览器中的登录将失效。"
        : "输入本机账号和密码，继续上次的工作。";
  function send(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const data = new FormData(e.currentTarget);
    const username = String(data.get("username") || "").trim();
    const current = String(data.get("current") || "");
    void submit(() => {
      if (user) return accounts.change(current, checkPassword(data));
      if (!setup) return accounts.login(username, current);
      const name = String(data.get("displayName") || "").trim();
      if (!name) throw new ApiError("请填写姓名。");
      return accounts.setup(name, username, checkPassword(data));
    });
  }
  return (
    <div className={css.signIn}>
      <div className={css.topBrand}>
        <Brand />
      </div>
      <div className={css.signInCenter}>
        <form className={css.loginForm} onSubmit={send} aria-busy={pending}>
          <h1>{title}</h1>
          <p>{description}</p>
          {notice && (
            <div role="status" className={css.message}>
              {notice}
            </div>
          )}
          {setup ? (
            <NewIdentity />
          ) : user ? (
            <div className={css.accountLine}>
              <b>{user.name}</b>
              <span>@{user.username}</span>
            </div>
          ) : (
            <label className={css.field}>
              登录名
              <input
                name="username"
                autoComplete="username"
                required
                autoCapitalize="none"
                spellCheck={false}
                placeholder="输入登录名"
                maxLength={40}
              />
            </label>
          )}
          {!setup && (
            <label className={css.field}>
              {first ? "临时密码" : user ? "当前密码" : "密码"}
              <input
                name="current"
                type="password"
                autoComplete="current-password"
                required
                maxLength={128}
                placeholder={first ? "输入管理员提供的临时密码" : "输入密码"}
              />
            </label>
          )}
          {(setup || user) && <NewPassword label={setup ? "管理员密码" : "新密码"} />}
          {error && (
            <p role="alert" className={css.formError}>
              {error}
            </p>
          )}
          <button type="submit" className={ui("primary") + " " + css.submit} disabled={pending}>
            {pending ? (
              <LoaderCircle className="spin" />
            ) : (
              <>
                {setup ? "创建并进入" : user ? "保存新密码" : "登录"}
                <ArrowRight />
              </>
            )}
          </button>
          {user && (
            <button
              type="button"
              disabled={pending}
              className={ui("text")}
              onClick={first ? logout : cancel}
            >
              {first ? "退出登录" : "取消"}
            </button>
          )}
        </form>
      </div>
      <div className={css.device}>
        <ShieldCheck /> 仅限本机访问
      </div>
    </div>
  );
}

// Keep unsent text in the current tab only. A native modal covers even an already
// open document dialog until the server confirms the exact same login.
function Reconnecting({ retry }: { retry: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const { tone } = useButtonTone();
  useEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return (
    <dialog
      ref={ref}
      closedby="none"
      aria-labelledby="reconnect-title"
      className={css.reconnect}
      onCancel={(event) => event.preventDefault()}
      onClose={(event) => {
        // Some browsers dispatch a non-cancelable close request on repeated Escape.
        const dialog = event.currentTarget;
        if (dialog.isConnected && !dialog.open) dialog.showModal();
      }}
    >
      <div className={ui("paper")} data-tone={tone}>
        <div className={css.reconnectBody}>
          <WifiOff size={23} />
          <h2 id="reconnect-title">暂时连不上本机服务</h2>
          <p>资料已隐藏，正在自动重连。请保留这个页面，验证通过后可以接着写。</p>
          <button className={ui("primary")} onClick={retry}>
            重新连接
          </button>
        </div>
      </div>
    </dialog>
  );
}

export default function SessionGate({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState>();
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const [change, setChange] = useState(false);
  const [offline, setOffline] = useState(false);
  const retry = useRef<() => void>(() => {});
  const active = useRef<AuthState | undefined>(undefined);
  const generation = useRef(0);
  const changing = useRef(false);
  const channel = useRef<BroadcastChannel | null>(null);
  const { tone } = useButtonTone();

  function install(next: AuthState, message = "") {
    const previous = active.current?.user;
    if (previous && previous.id !== next.user?.id) {
      // Do not restore another person's workspace on a shared browser.
      history.replaceState(null, "", location.pathname);
    }
    bindVisit(next.user?.visit);
    active.current = next;
    setOffline(false);
    setChange(false);
    setError("");
    setNotice(message);
    setState(next);
  }

  useEffect(() => {
    let alive = true;
    const sync = async () => {
      if (changing.current) return;
      const seq = ++generation.current;
      try {
        const next = await accounts.session();
        if (!alive || generation.current !== seq) return;
        const previous = active.current;
        setOffline(false);
        if (
          previous &&
          previous.user?.id === next.user?.id &&
          previous.user?.visit === next.user?.visit &&
          previous.setup_required === next.setup_required
        )
          return;
        install(next, previous?.user && !next.user ? "登录已失效，可能是权限有变动，请重新登录。" : "");
      } catch (e) {
        if (!alive || generation.current !== seq) return;
        if (active.current?.user) {
          if (e instanceof ApiError && (e.status === 401 || e.status === 403))
            install({ setup_required: false, user: null }, "登录已失效，请重新登录。");
          else setOffline(true);
        } else if (!active.current) {
          setError(e instanceof ApiError ? e.message : "暂时无法验证登录状态。");
        }
      }
    };
    const check = () => {
      if (document.visibilityState !== "hidden") void sync();
    };
    retry.current = check;
    const expire = () => {
      ++generation.current;
      install({ setup_required: false, user: null }, "登录已失效，请重新登录。");
      if (!changing.current) void sync();
    };
    if (typeof BroadcastChannel === "function") {
      channel.current = new BroadcastChannel("youju:session");
      channel.current.onmessage = sync;
    }
    void sync();
    const refresh = window.setInterval(check, 5000);
    window.addEventListener("focus", check);
    window.addEventListener("online", check);
    window.addEventListener("pageshow", check);
    window.addEventListener("youju:expired", expire);
    document.addEventListener("visibilitychange", check);
    return () => {
      alive = false;
      clearInterval(refresh);
      window.removeEventListener("focus", check);
      window.removeEventListener("online", check);
      window.removeEventListener("pageshow", check);
      window.removeEventListener("youju:expired", expire);
      document.removeEventListener("visibilitychange", check);
      channel.current?.close();
      channel.current = null;
      bindVisit();
    };
  }, []);

  async function submit(action: () => Promise<AuthState>) {
    if (changing.current) return;
    changing.current = true;
    ++generation.current;
    setPending(true);
    setError("");
    try {
      const next = await action();
      install(next);
      channel.current?.postMessage("changed");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "操作失败，请重试。");
    } finally {
      changing.current = false;
      setPending(false);
    }
  }
  const logout = () => submit(accounts.logout);
  const user = state?.user;
  const cover = offline && <Reconnecting retry={() => retry.current()} />;
  if (user && !user.must_change && !change) {
    return (
      <Account.Provider
        key={user.visit}
        value={{
          user,
          logout,
          changePassword: () => {
            setChange(true);
            setError("");
          },
        }}
      >
        <div hidden={offline} inert={offline} className={css.authenticated}>
          {error && (
            <div role="alert" className={css.logoutError}>
              {error}
            </div>
          )}
          {children}
        </div>
        {cover}
      </Account.Provider>
    );
  }
  return (
    <>
      <div className={ui("paper")} data-tone={tone} hidden={offline} inert={offline}>
        {state ? (
          <SignIn
            key={user?.visit || String(state.setup_required)}
            state={state}
            submit={submit}
            logout={logout}
            cancel={() => {
              setChange(false);
              setError("");
            }}
            notice={notice}
            pending={pending}
            error={error}
          />
        ) : (
          <div role="status" className={css.loading}>
            {error ? (
              <>
                {error}
                <button className={ui("secondary")} onClick={() => location.reload()}>
                  重试
                </button>
              </>
            ) : (
              <>
                <LoaderCircle className="spin" />
                正在连接有据
              </>
            )}
          </div>
        )}
      </div>
      {cover}
    </>
  );
}
