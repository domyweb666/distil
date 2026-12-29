import type { Metadata } from "next";
// 介面字用系統字（設計系統的 --ap-font）。這兩套只給「內容」用：文章標題的襯線、程式碼的等寬。
// 走 npm 的 fontsource 可變字體，打包時從 node_modules 帶進來，不連 Google。
import "@fontsource-variable/noto-serif-tc";
import "@fontsource-variable/jetbrains-mono";

// Domy 桌面設計系統的代號（從 E:\domy-design 複製來的，不准手改；scripts/sync-design.mjs）。
// 要排在 app 自己的 CSS 前面。
import "../design/domy-desktop.css";
import "../design/domy-desktop-sunji.css";
import "./globals.css";
import "./styles/harvest.css";
import "./styles/map.css";
import "./styles/article.css";
import "./styles/chat.css";
import "./styles/shell.css";
import "./styles/support.css";
import { Providers } from "./providers";
import { AppShell } from "@/components/layout/AppShell";
import { THEME_BOOT_SCRIPT } from "@/lib/theme";

export const metadata: Metadata = {
  title: "筍記",
  description: "筆記丟進來，文章長出來。",
  icons: { icon: "/sunji-mark.png" },
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    // data-theme 不寫死：下面的 inline script 在首繪前依設定（快取）與系統深淺色決定，
    // 深色使用者不會先看到一片白再切過去。suppressHydrationWarning 是因為這個屬性
    // 由 script 在 client 加上，server 端的 HTML 沒有它。
    <html lang="zh-Hant" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_BOOT_SCRIPT }} />
      </head>
      <body>
        <Providers>
          <AppShell>{children}</AppShell>
        </Providers>
      </body>
    </html>
  );
}
