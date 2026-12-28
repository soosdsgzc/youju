import { useState } from "react";
import {
  Braces,
  ChevronRight,
  Check,
  Download,
  FileSpreadsheet,
  MessageSquareText,
  Files,
  Plug2,
} from "lucide-react";
import { type Source } from "../../lib/connections";
import { CopyText, ui } from "./shared";
import css from "./company.module.css";

export const scopeName = { both: "任务和消息", tasks: "仅任务表", messages: "仅消息" };
const scopes = [
  ["both", Files],
  ["tasks", FileSpreadsheet],
  ["messages", MessageSquareText],
] as const;

export function DownloadKit() {
  return (
    <a className={css.download} href="/api/connections/kit" download="youju-connect-v1.zip">
      <Download size={15} />
      下载接入包
    </a>
  );
}

export function NewSource({
  busy,
  create,
}: {
  busy: boolean;
  create: (name: string, scope: Source["scope"]) => Promise<void>;
}) {
  const [name, setName] = useState("");
  const [scope, setScope] = useState<Source["scope"]>("both");
  const invalid = /[\\/:*?<>|]/.test(name);
  const disabled = busy || !name.trim() || invalid;
  return (
    <form
      className={css.creation}
      onSubmit={(e) => {
        e.preventDefault();
        if (!disabled) void create(name.trim(), scope);
      }}
    >
      <h3>添加来源</h3>
      <p className={css.hint}>由公司授权的程序把飞书、企业微信或自建系统的资料按统一格式送到本机。</p>
      <label htmlFor="youju-source-name">来源名称</label>
      <input
        id="youju-source-name"
        name="sourceName"
        aria-label="来源名称"
        disabled={busy}
        autoComplete="off"
        placeholder="例如，研发项目组"
        value={name}
        maxLength={48}
        required
        aria-invalid={invalid}
        onChange={(e) => setName(e.target.value)}
      />
      {invalid && (
        <p className={css.alert} role="alert">
          请使用简短的来源名，不要填写网址或文件路径。
        </p>
      )}
      <fieldset disabled={busy}>
        <legend>允许接收</legend>
        <div className={css.choices}>
          {scopes.map(([value, Icon]) => (
            <label key={value} className={css.choice}>
              <input
                type="radio"
                name="scope"
                aria-label={scopeName[value]}
                checked={scope === value}
                onChange={() => setScope(value)}
              />
              <Icon size={18} />
              {scopeName[value]}
              {scope === value && <Check size={14} className={css.tick} />}
            </label>
          ))}
        </div>
      </fieldset>
      <p className={css.hint}>创建后会在本机保存一份独立凭据。无需在网页填写账号或密钥。</p>
      <div className={css.actions}>
        <button type="submit" className={ui("primary")} disabled={disabled}>
          {busy ? "正在创建" : "创建来源"}
        </button>
      </div>
    </form>
  );
}

export function SourceGuide({
  source,
  endpoint,
  change,
  sample,
  busy,
}: {
  source: Source;
  endpoint: string;
  change: (s: Source) => Promise<void>;
  sample: (s: Source) => Promise<void>;
  busy: boolean;
}) {
  const [protocol, setProtocol] = useState<"api" | "mcp">("api");
  const [confirming, setConfirming] = useState(false);
  const isApi = protocol === "api";
  const credentials = "data/connections/" + source.source_id + "/.env";
  const port = new URL(endpoint).port;
  const portOption = port === "8000" ? "" : " --port " + port;
  const command = isApi
    ? "backend/.venv/bin/python scripts/connect/send.py --source " +
      source.source_id +
      portOption +
      " --example " +
      source.scope
    : "scripts/connect/.venv/bin/python scripts/connect/mcp_server.py --source " +
      source.source_id +
      portOption;
  return (
    <div className={css.guide}>
      <div className={css.section}>
        <div>
          <h3>{source.name}</h3>
          <small>
            {scopeName[source.scope]} ·{" "}
            {source.enabled
              ? source.received
                ? "已收到 " + source.received + " 批"
                : "等待正式投递"
              : "已暂停"}
          </small>
        </div>
        <button className={ui("text")} disabled={busy} onClick={() => setConfirming(!confirming)}>
          {confirming ? "取消" : source.enabled ? "暂停接收" : "恢复接收"}
        </button>
      </div>
      {confirming && (
        <div className={css.confirm}>
          <p>
            {source.enabled
              ? "暂停后将拒绝该来源的新投递，已收到的资料和对话不受影响。"
              : "将允许该来源使用原凭据继续投递。"}
          </p>
          <button
            className={ui("secondary sm")}
            disabled={busy}
            onClick={async () => {
              await change(source);
              setConfirming(false);
            }}
          >
            {source.enabled ? "确认暂停" : "确认恢复"}
          </button>
        </div>
      )}
      <div className={css.protocol} role="group" aria-label="接入方式">
        <button aria-pressed={isApi} onClick={() => setProtocol("api")}>
          <Braces size={16} />
          普通接口
        </button>
        <button aria-pressed={!isApi} onClick={() => setProtocol("mcp")}>
          <Plug2 size={16} />
          本机 MCP
        </button>
      </div>
      <p className={css.hint}>
        {isApi
          ? "公司接入程序在这台电脑上运行，按接入包的格式向下方地址提交 JSON。"
          : "由支持本地 MCP 的客户端启动投递工具。请按接入包说明安装独立依赖，用绝对路径配置 stdio。工具只能投递资料。"}
      </p>
      <div className={css.code}>
        <small>{isApi ? "POST · 本机接收地址" : "本机启动命令 · 从产品目录运行"}</small>
        <code>
          {isApi ? (
            <>
              {new URL(endpoint).origin}
              <wbr />
              {new URL(endpoint).pathname}
            </>
          ) : (
            command
          )}
        </code>
        <CopyText key={protocol} text={isApi ? endpoint : command}>
          {isApi ? "复制地址" : "复制命令"}
        </CopyText>
      </div>
      <details className={css.details}>
        <summary>
          <ChevronRight size={14} />
          {isApi ? "凭据位置与试收命令" : "凭据位置和工具权限"}
        </summary>
        <p>默认凭据文件在产品目录下，仅由同机程序读取。不要分享文件内容。</p>
        <code>{credentials}</code>
        {isApi ? (
          <>
            <p>在产品目录执行以下命令，检查同机投递。</p>
            <code>{command}</code>
            <CopyText text={command}>复制试收命令</CopyText>
          </>
        ) : (
          <p>仅提供 youju_submit_batch，不会读取对话或改表。请保留客户端的工具调用确认。</p>
        )}
      </details>
      <div className={css.actions}>
        {source.enabled && (
          <button className={ui("primary")} disabled={busy} onClick={() => sample(source)}>
            试收公开样例
          </button>
        )}
        <DownloadKit />
      </div>
    </div>
  );
}
