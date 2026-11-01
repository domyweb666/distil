# Handoff：手感與一致性審查全部收完、改寫改名、舊叢集退役、新圖示、整個 app 照 domyweb 字體規格，v1.1.8 本機已出包

> 產出時間：2026-11-02 00:36（同日稍晚補：整個 app 換字體規格，見下）
> 接續上一份（2026-11-01 06:03）：.vibe/handoff/archive/2026-11-01-0603.md
> 分支 master，最後 commit 2dc1b18（之後還有這份 handoff 的更新）。遠端停在 bbdc1c5，本機有 7 個 commit 沒推（版號 1.1.8、新圖示、#57/#22、長文排版、handoff、全站字體、這次更新）。

## ✅ 這次完成了什麼

- 手感第 4 批（字與詞）324e683：頁標題三種 class、省略號統一「⋯」、介面「草稿」全換「文章」、筆記面板狀態列、Icon 名稱型別化、空狀態文案。
- 手感第 5 批 6e1e120：共用 `Dialog`、`ContextMenu`、`InlineEdit`、`ask()`（lib/confirm.ts）、`deferDelete()`（延後刪＋復原）；全站 window.prompt／confirm／alert 歸零；零碎九條（#61 #41 #36 #33 #31 #55 #50 #37 #29）。
- 「風格潤飾」全站改「改寫」4fbd40c，後端改寫 API 的錯誤訊息同步改；書章按鈕「重寫」改「重新生成」5295467。詞彙表定案。
- 舊叢集（TopicCluster）前端退役 9bb7389：刪 /clusters 頁、刪發現頁 AnalysisDiagnostic（它的「補產」會繞過開關用舊路徑真的生文章）；收成頁「快長好了」改讀 /leiden/map。
- 後端 threshold.py 的舊叢集自動命名改看 `auto_cluster_maintenance`（已關）c95c545，加 smoke test，後端 269 passed。
- 一致性收齊：色碼 token e393baf、按鈕 class 7c81b9c、字級階 d2b0dcc（text-[Npx] 剩 0）。C1～C10 全部處理。
- 收尾三條 5295467：#57 串流節流＋markdown 快取、#22 報讀標記（問問歷史拆巢狀按鈕、長出頁比例條 aria）、#21 對比主題（在 3fceab6）。
- 長文排版照多米給的 `E:\domyweb-main\docs\文章頁字體規格.md` 3fceab6：閱讀 tokens（全 clamp）、`.read-body` 掛到文章編輯器／問問 AI 回答／筆記內文與筆記編輯器／發現頁內文；文章標題 44 px Noto Serif TC 700；行高 1.9（#53 結案）。
- 新圖示（柔霧立體竹筍，紫底圓角）c633cd7：Tauri 全尺寸、ico/icns、Store 方塊、側欄 logo、favicon。
- 整個 app 照 domyweb 字體規格 2dc1b18（多米選「整個 app 都換」）：介面七級字級直接接到規格 token（12.5／14.5／18／19／25／44／30），body 改系統字（微軟正黑），h1–h4、.font-serif、三種標題 class 改 Noto Serif TC 700。1024 與 1280 逐頁量過沒有按鈕被擠斷、沒有字溢出；文章頁頂部工具列在 1280 也會折成兩排（本來就是 flex-wrap，1024 原本就兩排）。
- 本機出包：`desktop/src-tauri/target/release/bundle/nsis/筍記_1.1.8_x64-setup.exe`。中文 productName 過 NSIS 沒問題。多米已裝上 1.1.8 並說「感覺很 ok」（那時還沒有新圖示與長文排版）。最新一次重打在全站字體之後，包含以上全部。

## 🚧 還沒做完 / 待決定

- **7 個 commit 沒推**。多米沒說推之前別推。
- **v1.1.8 沒正式出版**：沒打 tag、沒 GitHub Release、沒 Mac 版。出版照 `docs/RELEASE.md` 四步；CI 從沒跑過中文 productName。
- **全站字體換完後多米還沒實際用過**：字變大約 10–20%，側欄、清單、按鈕都跟著變。等他回饋哪裡太擠或太大。
- 規格裡的 Special Elite（眉標、麵包屑用的英文打字機字）沒有導入，app 的小標籤還是 JetBrains Mono。要不要換等多米說。
- 文章頁頂部工具列在 1280 寬會折兩排；要一排的話得把「引用 N 則／字數」或改寫按鈕的字收進選單。
- **問問 AI 回答的新排版沒實看**：資料庫裡沒有存著的對話，送一題才看得到（會燒額度）。
- **夜筍下的新角色色、對比主題、Narrator** 都沒實機看過。
- **待多米實機驗**：刪除後按「復原」、拖 .md 進格子、系統文字 125%、深淺色即時切、啟動白幀、按下手感、問問跟捲。
- **閘門**：1 的「成功的感覺」空；2 新的眼睛一次都沒測（方向 A 是多米先選的、toast 時長待盲測）；3 最差機器沒量（#52、#56 等這個）；4 三條待多米回（主要發行管道、下載頁 SmartScreen 說明、解除安裝說清楚資料留在 ~/.ainote）；5 未開。
- 後端 `POST /drafts/generate` 不受 `legacy_draft_auto_trigger` 擋，前端已無入口，先留著。

## 📌 關鍵決策（這次定下來的，下次別再爭論）

- 詞彙：「改寫」取代「潤飾／重寫」；「文章」取代「草稿」；書章的再生成叫「重新生成」。程式內部識別字（draft、style_polish）不動。
- /clusters 刪除、舊叢集前端退役；舊叢集後端仍會分配新筆記（純計算），命名跟著 `auto_cluster_maintenance` 關。
- 全站字級只用 Tailwind `text-xs/sm/base/lg/xl/2xl/display`（指到 --fs-*，現在＝規格的 12.5／14.5／18／19／25／44／30）；禁止 `text-[Npx]`。長文本體另掛 `.read-body`／`.draft-prose`（行高 1.9、段距、標題、引言）。字體：內文 --font-read，標題 --font-heading。
- 顏色用 --danger/--caution/--ok（含 -ink/-soft/-line）、--orange/--violet、--accent-contrast；按鈕只挑 globals.css「按鈕的其餘幾種」那段的 class。
- 新對話框用 `<Dialog>`、確認用 `await ask()`、刪除用 `deferDelete()`、改名用 `<InlineEdit>`；不要再寫 `fixed inset-0` 或 window.confirm。
- `--font-read`／`--font-heading` 必須定義在 `body`（next/font 變數掛在 body，放 :root 整個值會作廢）。
- dev 後端改檔後 reload 一定卡死：直接 preview_stop／殺三層進程樹重啟（這次又踩兩次）。

## 📂 下個會話最重要的檔案

- `.uiux-win/審查紀錄.md` ← 改法進度段（第 1～5 批、收尾），`:228` 起
- `.uiux-win/一致性審查-2026-11-01.md` ← C1～C10 狀態與 commit
- `.uiux-win/閘門紀錄.md` ← 五道閘門現況
- `frontend/app/globals.css` ← 所有 token（UI 字級、角色色、閱讀排版、按鈕 class、forced-colors）
- `E:\domyweb-main\docs\文章頁字體規格.md` ← 多米給的長文規格原件
- `docs/RELEASE.md` ← 出版四步與「改名 Distil → 筍記」那節要盯的三件事
- `desktop/src-tauri/tauri.conf.json`（version 1.1.8）、`desktop/app-icon.png`（圖示母檔）

## ⏭️ 下一步從哪繼續

1. `git status`、`git log --oneline -8`，確認工作區乾淨、7 個 commit 還在本機。
2. 看背景重打的安裝檔有沒有成功：`ls -la desktop/src-tauri/target/release/bundle/nsis/`，`筍記_1.1.8_x64-setup.exe` 時間應該是 2026-11-02 凌晨。沒有的話照 RELEASE.md「本機驗證流程」三步重打（frontend export → pyinstaller → tauri build --bundles nsis；先確認沒有 dev 後端或桌面版在跑）。
3. 問多米：(a) 新字體用起來哪裡太擠、太大；(b) 要不要推那 7 個 commit、要不要正式出 v1.1.8（打 tag 讓 CI 出 Windows＋Mac）。
4. 多米要出版：先推 master，再 `git tag v1.1.8 && git push origin v1.1.8`，盯 Actions 的 Windows job NSIS 階段與 Release 資產檔名（中文）。
5. 之後的工作在閘門 2、3（找真人、找最差機器），不是程式。

## 🗑️ 這次會話的雜訊（下次別重新討論）

- /clusters 曾被誤判「零入口」：其實收成頁「快長好了」有連（網址是 template literal，grep `href="/clusters"` 抓不到）。已更正 C10。
- 按鈕統計用 regex `[^>]*` 會在 `=>` 斷掉、數字不準；要數按鈕用 tag 解析（scratchpad 的 list_buttons.py 那套）。
- 安裝檔的 NSIS 裝前 hook 在多米這台實跑過了（v1.0.0 → 1.1.8），他回報 ok。
- 本機有 cargo 1.95，可以整條本機出包，不用靠 CI 驗。
