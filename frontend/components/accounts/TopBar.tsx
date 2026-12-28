import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { ChevronDown, KeyRound, LogOut, Building2, UsersRound } from "lucide-react";
import { ui } from "../dialogue/shared";
import { Brand, useAccount } from "./SessionGate";
import css from "./accounts.module.css";

export type Area = "workbench" | "admin" | "sources" | "inbox";

export function Profile() {
  const identity = useAccount();
  const [opened, setOpened] = useState(false);
  const node = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!opened) return;
    const outside = (e: Event) => {
      if (!node.current?.contains(e.target as Node)) setOpened(false);
    };
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpened(false);
        trigger.current?.focus();
      }
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("focusin", outside);
    document.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("focusin", outside);
      document.removeEventListener("keydown", key);
    };
  }, [opened]);
  if (!identity) return null;
  const { user, logout, changePassword } = identity;
  return (
    <div ref={node} className={css.profile}>
      <button
        className={css.avatar}
        aria-label={"账号菜单，" + user.name}
        title={user.name}
        ref={trigger}
        aria-expanded={opened}
        onClick={() => setOpened(!opened)}
      >
        <span>{Array.from(user.name)[0]}</span>
        <ChevronDown />
      </button>
      {opened && (
        <div className={css.dropdown}>
          <div>
            <b>{user.name}</b>
            <small>
              @{user.username} · {user.role === "admin" ? "管理员" : "成员"}
            </small>
          </div>
          <button onClick={changePassword}>
            <KeyRound />
            修改密码
          </button>
          <button
            onClick={() => {
              setOpened(false);
              void logout();
            }}
          >
            <LogOut />
            退出登录
          </button>
        </div>
      )}
    </div>
  );
}

export function TopBar({
  area = "workbench",
  pending = 0,
  children,
  actions,
}: {
  area?: Area;
  pending?: number;
  children?: ReactNode;
  actions?: ReactNode;
}) {
  const identity = useAccount();
  const pendingDescription = useId();
  return (
    <div role="banner" className={ui("top") + " " + (identity ? css.top : "")}>
      <Brand />
      {identity && (
        <nav className={css.links} aria-label="主导航">
          <a href="#workbench" aria-current={area === "workbench" ? "page" : undefined}>
            工作台
          </a>
          <a
            href="#inbox"
            aria-label="企业资料"
            aria-current={area === "inbox" ? "page" : undefined}
            aria-describedby={pending ? pendingDescription : undefined}
            title={pending ? pending + " 批待选用" : undefined}
          >
            企业资料
            {pending > 0 && (
              <span className={css.unread} aria-hidden="true">
                {pending > 99 ? "99+" : pending}
              </span>
            )}
            {pending > 0 && (
              <span id={pendingDescription} hidden>
                {pending} 批待选用
              </span>
            )}
          </a>
          {identity.user.role === "admin" && (
            <a href="#admin" aria-current={area === "admin" || area === "sources" ? "page" : undefined}>
              管理台
            </a>
          )}
        </nav>
      )}
      {children}
      <div className={ui("fill")} />
      {actions}
      <Profile />
    </div>
  );
}

export function DetailLinks({ close }: { close: () => void }) {
  const identity = useAccount();
  if (!identity) return null;
  return (
    <div className={css.detailLinks}>
      <a href="#inbox" onClick={close}>
        <Building2 />
        企业资料
      </a>
      {identity.user.role === "admin" && (
        <a href="#admin" onClick={close}>
          <UsersRound />
          管理台
        </a>
      )}
      <button
        onClick={() => {
          close();
          void identity.logout();
        }}
      >
        <LogOut />
        退出登录
      </button>
    </div>
  );
}
