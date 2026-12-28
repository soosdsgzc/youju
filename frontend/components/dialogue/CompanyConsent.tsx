import { useEffect, useState } from "react";
import { Modal } from "../Common";
import { connections } from "../../lib/connections";
import type { Session } from "./shared";
import css from "./company.module.css";

export function CompanyConsent({ s, done }: { s: Session; done: () => void }) {
  const [target, setTarget] = useState<Awaited<ReturnType<typeof connections.model>>>();
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const abort = new AbortController();
    connections
      .model(abort.signal)
      .then((value) => {
        if (!abort.signal.aborted) setTarget(value);
      })
      .catch(() => {
        if (!abort.signal.aborted) setFailed(true);
      });
    return () => abort.abort();
  }, []);
  const first = s.w?.company_sources?.[0];
  if (!first) return null;
  return (
    <Modal title="确认使用企业资料" onClose={s.cancelConsent}>
      <div className={"dialog-body " + css.consent}>
        <p>
          核对「{first.project}
          」时，将把必要的任务字段、新消息和相关历史依据发送给下方模型服务，按模型用量计费。
        </p>
        {failed ? (
          <p role="alert">未能核实模型配置，请关闭后重试。</p>
        ) : !target ? (
          <p role="status">正在核实模型配置…</p>
        ) : (
          <>
            <strong>
              {target.model_target} · {target.model}
            </strong>
            {target.api_key_configured ? (
              <p>
                {first.sample
                  ? "含试收样例，继续会真实调用模型。若另加了其他资料，也请确认已获授权。"
                  : "请先确认公司允许将这批资料交给该服务。"}
                不会修改原系统或对外发消息。
              </p>
            ) : (
              <p role="alert">尚未配置模型凭据，资料已保存在本机。</p>
            )}
          </>
        )}
      </div>
      <div className="dialog-actions">
        <button className="secondary" onClick={s.cancelConsent}>
          暂不分析
        </button>
        <button
          className="primary"
          disabled={!!s.mode || !target?.api_key_configured}
          onClick={async () => {
            if (await s.confirmConsent()) done();
          }}
        >
          已获授权，开始分析
        </button>
      </div>
    </Modal>
  );
}
