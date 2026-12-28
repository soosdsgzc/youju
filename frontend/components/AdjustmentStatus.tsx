import { useEffect, useRef, type ReactNode } from "react";

export function AdjustmentStatus({
  error,
  updated,
  acknowledge,
}: {
  error: ReactNode;
  updated: boolean;
  acknowledge: () => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const failed = !!error;
  useEffect(() => {
    // Only scroll the modal, never the workbench behind it.
    if (!box.current || (!failed && !updated)) return;
    const body = box.current.closest(".dialog-body");
    if (body) body.scrollTop = body.scrollHeight;
  }, [failed, updated]);
  return (
    <div ref={box}>
      {error ||
        (updated && (
          <div role="status" className="updated-draft">
            工作区已更新。草稿已保留，请重新核对字段、原话和关联提醒。
            <button type="button" className="link" onClick={acknowledge}>
              我已重新核对
            </button>
          </div>
        ))}
    </div>
  );
}
