import { useEffect, useSyncExternalStore } from "react";
import { useButtonTone } from "../ButtonTone";
import { CompanyInbox } from "../dialogue/CompanyInbox";
import { ui, type Session } from "../dialogue/shared";
import { useAccount } from "./SessionGate";
import { TopBar, type Area } from "./TopBar";
import { Members } from "./Members";
import css from "./portal.module.css";

function subscribe(refresh: () => void) {
  window.addEventListener("hashchange", refresh);
  window.addEventListener("popstate", refresh);
  return () => {
    window.removeEventListener("hashchange", refresh);
    window.removeEventListener("popstate", refresh);
  };
}

export function useArea(): Area {
  const identity = useAccount();
  const hash = useSyncExternalStore(
    subscribe,
    () => location.hash,
    () => "",
  );
  const restricted = identity?.user.role === "member" && (hash === "#admin" || hash === "#sources");
  useEffect(() => {
    if (restricted) location.replace("#inbox");
  }, [restricted]);
  if (!identity) return "workbench";
  if (hash === "#inbox" || restricted) return "inbox";
  if (hash === "#admin") return "admin";
  if (hash === "#sources") return "sources";
  return "workbench";
}

export function Portal({ area, s }: { area: Exclude<Area, "workbench">; s: Session }) {
  const { tone } = useButtonTone();
  const inbox = area === "inbox";
  const title = inbox ? "企业资料" : "管理台";
  useEffect(() => {
    const previous = document.title;
    document.title = title + " · 有据 | NOEMA";
    window.scrollTo(0, 0);
    return () => {
      document.title = previous;
    };
  }, [title, area]);
  return (
    <div className={ui("paper") + " " + css.portal} data-tone={tone}>
      <TopBar area={area} />
      <div role="main" className={css.body} data-area={area}>
        <div className={css.heading}>
          <h1>{title}</h1>
          <p>
            {inbox
              ? "查看收到的任务表与沟通记录，选择一批加入对话。"
              : "管理团队成员、资料权限和公司系统的接入。"}
          </p>
        </div>
        {!inbox && (
          <nav aria-label="管理台导航" className={css.sections}>
            <a href="#admin" aria-current={area === "admin" ? "page" : undefined}>
              成员与权限
            </a>
            <a href="#sources" aria-current={area === "sources" ? "page" : undefined}>
              接入管理
            </a>
          </nav>
        )}
        {area === "admin" ? (
          <Members />
        ) : (
          <div className={css.content}>
            <CompanyInbox
              key={area}
              s={s}
              close={() => {
                location.hash = "workbench";
              }}
              initialQuery=""
              inline={area}
            />
          </div>
        )}
      </div>
    </div>
  );
}
