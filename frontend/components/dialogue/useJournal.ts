import { useEffect, useRef, useState } from "react";
import { ApiError, type Workspace } from "../../lib/api";
import { conversations, type Journal } from "../../lib/conversation";

// Only poll the read endpoint. A lost POST must never cause automatic analysis or duplicate questions.
export function useJournal(w: Workspace | null, running: boolean) {
  const [data, setData] = useState<Journal>();
  const [error, setError] = useState("");
  const [sending, setSending] = useState(false);
  const [reload, setReload] = useState(0);
  const version = useRef(0);
  const lock = useRef(false);
  const retry = useRef<{ id: string; text: string } | undefined>(undefined);
  const id = w?.workspace_id;
  const seq = w?.batch_seq;
  const revision = w?.revision;
  const analyzed = !!w?.analysis;
  useEffect(() => {
    // A write can complete just as analysis finishes. Read again when the write
    // settles so its earlier queued snapshot cannot mask a completed reply.
    if (!id || !seq || sending) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    async function read() {
      const ticket = version.current;
      try {
        const next = await conversations.read({ workspace_id: id!, batch_seq: seq! }, controller.signal);
        if (ticket === version.current && !controller.signal.aborted && !lock.current) {
          setData(next);
          if (!retry.current) setError(next.archive ? "本批已经归档，请刷新打开最新对话。" : "");
        }
      } catch {
        if (!controller.signal.aborted) setError("对话记录暂时无法读取，请重新载入。");
      }
      if (running && !controller.signal.aborted) timer = setTimeout(read, document.hidden ? 2300 : 540);
    }
    void read();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [id, seq, revision, analyzed, running, reload, sending]);
  async function post(text: string, withdraw?: string) {
    if (!w || lock.current) return false;
    lock.current = true;
    setSending(true);
    const ticket = ++version.current;
    const turn = withdraw ?? (retry.current?.text === text ? retry.current.id : crypto.randomUUID());
    try {
      const result = await conversations.ask(w, text, turn, !!withdraw);
      if (ticket === version.current) {
        setData(result);
        setError("");
        retry.current = undefined;
      }
      return true;
    } catch (e) {
      if (!withdraw) retry.current = { text, id: turn };
      setError(e instanceof ApiError ? e.message : "问题暂未保存。请检查本机服务。");
      return false;
    } finally {
      lock.current = false;
      setSending(false);
    }
  }
  return {
    journal: data?.batch_id === w?.batch_id ? data : undefined,
    post,
    sending,
    error,
    retry: () => {
      retry.current = undefined;
      setReload((n) => n + 1);
    },
  };
}
