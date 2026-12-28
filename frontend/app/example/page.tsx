"use client";

import Link from "next/link";
import { ArrowLeft, ArrowRight } from "lucide-react";
import { Brand } from "../../components/Navigation";
import { useButtonTone } from "../../components/ButtonTone";
import { Summary } from "../../components/Summary";
import { preview } from "../../lib/api";
import analysis from "./analysis.json";

// Read-only excerpt from the verified B batch. Only the public CSV pair and
// current findings are included. Never register it as a local workspace.
const example = preview.parse({
  ...analysis,
  workspace_id: "ws_000000000000",
  batch_id: "example-b2",
  batch_seq: 2,
  revision: 1,
  files: {
    task_table: { name: "tasks.csv", task_count: analysis.tasks.length },
    chat: {
      name: "chat.csv",
      record_count: analysis.chats.length,
      duplicate_count: 0,
      raw_record_count: analysis.chats.length,
    },
  },
  columns: { task_table: Object.keys(analysis.tasks[0]), chat: Object.keys(analysis.chats[0]) },
  chat_duplicate_count: 0,
  seen_duplicate_count: 0,
  new_record_count: analysis.chats.length,
  evidence_keys: {},
  history: { has_history: false, quotes: {}, seen_count: 0 },
  warnings: [],
  can_export: false,
  blocking_reasons: [],
  exported: { available: false, snapshot_revision: null, exported_at: null },
});

export default function Example() {
  const { tone } = useButtonTone();
  return (
    <div className="example-page">
      <header data-tone={tone}>
        <Brand />
        <span>解读示例</span>
        <Link className="quiet" href="/">
          <ArrowLeft />
          返回工作台
        </Link>
      </header>
      <main>
        <div className="page brief">
          <div className="example-note">
            <span>
              <b>只读示例</b>　来自示例文件的分析记录，查看不计费。
            </span>
            <Link href="/" className="link">
              用自己的文件 <ArrowRight />
            </Link>
          </div>
          <Summary w={example} />
        </div>
      </main>
    </div>
  );
}
