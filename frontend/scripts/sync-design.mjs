// 從 domy-design 複製桌面版設計代號進 frontend/design/（照藕記 scripts/sync-design.mjs 抄的）。
// 為什麼複製而不裝成 npm 套件：domy-design 是私人 repo，當依賴的話 CI 要另外給 GitHub 權限；
// 複製進來，這裡 commit 的就是 app 實際用的那份，CI 跟沒裝 domy-design 的電腦都能 build。
// 用法：
//   node scripts/sync-design.mjs           複製（domy-design 改了、跑過 npm run build:css 之後）
//   node scripts/sync-design.mjs --check   只比對，不一樣就 exit 1
// domy-design 不在 E:\domy-design 的話，設 DOMY_DESIGN=<路徑>
import { copyFileSync, existsSync, mkdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = fileURLToPath(new URL("..", import.meta.url));
const SRC = process.env.DOMY_DESIGN || "E:/domy-design";
const DEST = join(ROOT, "design");
const FILES = ["css/domy-desktop.css", "css/domy-desktop-sunji.css", "ts/desktopTokens.ts"];

if (!existsSync(join(SRC, "tokens/desktop.json"))) {
  console.error(`[sync-design] 找不到 domy-design：${SRC}（用 DOMY_DESIGN=<路徑> 指定）`);
  process.exit(2);
}

// git 可能把文字檔換成 CRLF，domy-design 是 LF；比對前統一，不然換台電腦 clone 就誤報
const read = (p) => readFileSync(p, "utf8").replace(/\r\n/g, "\n");

const check = process.argv.includes("--check");
const stale = [];
mkdirSync(DEST, { recursive: true });
for (const f of FILES) {
  const from = join(SRC, f);
  const name = f.split("/").pop();
  const to = join(DEST, name);
  const same = existsSync(to) && read(from) === read(to);
  if (same) continue;
  if (check) stale.push(f);
  else {
    copyFileSync(from, to);
    console.log(`[sync-design] 已更新 design/${name}`);
  }
}

if (check && stale.length) {
  console.error(`[sync-design] design/ 跟 domy-design 不一樣：${stale.join("、")}。跑 node scripts/sync-design.mjs`);
  process.exit(1);
}
console.log(check ? "[sync-design] design/ 跟 domy-design 一致" : "[sync-design] 完成");
