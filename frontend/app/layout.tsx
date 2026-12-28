import type { Metadata, Viewport } from "next";
import "./globals.css";

export const viewport: Viewport = { viewportFit: "cover" };

export const metadata: Metadata = {
  title: "有据 · 任务核对台 | NOEMA",
  description: "有据 AI 项目助理对照任务表检查聊天中的变更与分歧，给出原话、跟进建议和进展汇报。",
  robots: { index: false, follow: false },
  icons: { icon: "/noema.png" },
};

export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN">
      <body>{children}</body>
    </html>
  );
}
