// README 截圖腳本（一次性工具，不進 CI）。
// 用法：前後端先開著（start-ai-note.bat），再跑
//   node scripts/shoot-readme.mjs
// 產出：docs/screenshots/*.png（1440×900）。
// playwright 沒裝在這個專案裡：借藕記那份（E:\Topoi\node_modules），或設 PLAYWRIGHT=<playwright 套件路徑>。
// 截到的是你自己的筆記庫，推上去之前先看過每一張。
import { mkdirSync } from "node:fs";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT || "E:/Topoi/node_modules/playwright");

const BASE = process.env.BASE_URL || "http://localhost:3200";
const OUT = fileURLToPath(new URL("../../docs/screenshots/", import.meta.url));
mkdirSync(OUT, { recursive: true });

// 轉場停在半路的畫面不能用（選中底色殘留、切色調後字還是舊色），截圖時一律關掉
const NO_MOTION = "*,*::before,*::after{transition:none!important;animation:none!important;caret-color:transparent!important}";

const browser = await chromium.launch();

async function open(path, { dark = false } = {}) {
  const ctx = await browser.newContext({
    viewport: { width: 1440, height: 900 },
    deviceScaleFactor: 1,
    colorScheme: dark ? "dark" : "light",
    locale: "zh-TW",
  });
  const page = await ctx.newPage();
  // 不能等 networkidle：筍記有 SSE 長連線與狀態輪詢，網路永遠不會靜止
  await page.goto(BASE + path, { waitUntil: "load" });
  await page.locator(".app-toolbar").waitFor();
  await page.addStyleTag({ content: NO_MOTION });
  await page.waitForTimeout(3500);
  return page;
}

async function shot(name, path, opts, prepare) {
  if (typeof opts === "function") { prepare = opts; opts = {}; }
  const page = await open(path, opts);
  try {
    if (prepare) await prepare(page);
    await page.waitForTimeout(600);
    await page.screenshot({ path: OUT + name + ".png" });
    console.log("[shoot]", name);
  } catch (e) {
    console.error("[shoot] 失敗", name, e.message.split("\n")[0]);
    process.exitCode = 1;
  } finally {
    await page.context().close();
  }
}

await shot("01-harvest", "/harvest");
await shot("03-notes", "/notes");
await shot("04-note-detail", "/notes", async (p) => {
  await p.locator("button.row").first().click();
  await p.locator('[role="dialog"]').waitFor();
  await p.waitForTimeout(1500);
});
await shot("05-search", "/notes", async (p) => {
  await p.keyboard.press("Control+k");
  await p.locator('[role="dialog"] input').fill("定價");
  await p.waitForTimeout(2500);
});
await shot("06-map", "/map");
await shot("07-article", "/drafts", async (p) => {
  await p.locator(".article-title").waitFor();
  await p.waitForTimeout(1500);
});
await shot("08-books", "/books", async (p) => {
  await p.locator("button.row").first().click();
  await p.locator("h2.title-lg").first().waitFor();
  await p.waitForTimeout(1000);
});
await shot("09-write", "/write");
await shot("10-styles", "/writing-styles");
await shot("11-import", "/import");
await shot("12-settings", "/settings");
await shot("13-dark", "/drafts", { dark: true }, async (p) => {
  await p.locator(".article-title").waitFor();
  await p.waitForTimeout(1500);
});
await shot("14-chat", "/chat", async (p) => {
  // 有舊對話就開最近那一則，畫面上才有 AI 引用筆記的回答
  const first = p.locator('[aria-label="對話紀錄"] [role="listitem"] button').first();
  if (await first.count()) {
    await first.click();
    await p.waitForTimeout(2000);
  }
});

await browser.close();
