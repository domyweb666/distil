import { readFileSync } from "node:fs";

/** @type {import('next').NextConfig} */

// 桌面版打包：NEXT_OUTPUT=export 時輸出純靜態檔（out/），由 FastAPI 同源掛載。
// - distDir 改走 .next-export，避免和開著的 dev server 搶 .next（歷史教訓：會互相蓋壞）
// - trailingSlash 讓每頁輸出成 <route>/index.html，StaticFiles(html=True) 才接得住深層網址
// - redirects() 靜態匯出不支援，略過（/gaps 等舊路徑只在 dev/伺服器模式轉址）
const isExport = process.env.NEXT_OUTPUT === "export";

// 設定頁「關於」的版本號，跟安裝檔同一個來源
const { version } = JSON.parse(
  readFileSync(new URL("../desktop/src-tauri/tauri.conf.json", import.meta.url), "utf8"),
);

const nextConfig = {
  env: { NEXT_PUBLIC_APP_VERSION: version },
  ...(isExport
    ? {
        output: "export",
        distDir: ".next-export",
        trailingSlash: true,
        images: { unoptimized: true },
      }
    : {
        async redirects() {
          // 缺漏/矛盾/抽象連結 三頁已合併成 /discoveries（AI 發現）
          return [
            { source: "/gaps", destination: "/discoveries?tab=gap", permanent: false },
            { source: "/contradictions", destination: "/discoveries?tab=contradiction", permanent: false },
            { source: "/insights", destination: "/discoveries?tab=insight", permanent: false },
          ];
        },
      }),
};

export default nextConfig;
