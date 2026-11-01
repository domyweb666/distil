import type { Metadata } from "next";
// 字型走 npm 的 fontsource 可變字體，打包時從 node_modules 帶進來，不連 Google。
// 原本 next/font/google 在 GitHub 的 mac runner 上抓 Noto TC 會拿到沒副檔名的網址、建置直接掛（v1.1.8）
import "@fontsource-variable/inter";
import "@fontsource-variable/noto-sans-tc";
import "@fontsource-variable/noto-serif-tc";
import "@fontsource-variable/jetbrains-mono";

import "./globals.css";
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
    // data-palette 不再寫死：下面的 inline script 在首繪前依設定（快取）與系統深淺色決定，
    // 夜筍使用者不會先看到一片筍肉色再切過去。suppressHydrationWarning 是因為這個屬性
    // 由 script 在 client 加上，server 端的 HTML 沒有它。
    <html lang="zh-Hant" suppressHydrationWarning>
      <head>
        {/* 字型由 fontsource 打包自帶（--font-* 變數在 globals.css），離線桌面版不連 googleapis */}
        <script dangerouslySetInnerHTML={{ __html: THEME_BOOT_SCRIPT }} />
      </head>
      <body
        className="grain"
      >
        <Providers>
          <div id="root" className="relative z-10 flex min-h-screen">
            <AppShell>{children}</AppShell>
          </div>
        </Providers>
      </body>
    </html>
  );
}
