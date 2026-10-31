import type { Metadata } from "next";

import "./globals.css";
import { Providers } from "./providers";
import { AppShell } from "@/components/layout/AppShell";

const inter={variable:""},notoSansTC={variable:""},notoSerifTC={variable:""},jetbrainsMono={variable:""};

export const metadata: Metadata = {
  title: "筍記",
  description: "筆記丟進來，文章長出來。",
  icons: { icon: "/sunji-mark.svg" },
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="zh-Hant" data-palette="sanctuary">
      <head>
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="anonymous" />
      </head>
      <body
        className={`${inter.variable} ${notoSansTC.variable} ${notoSerifTC.variable} ${jetbrainsMono.variable} grain`}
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
