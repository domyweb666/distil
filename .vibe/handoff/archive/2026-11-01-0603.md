# Handoff：改名 Distil → 筍記（A 案）已進 master 未出版；一致性審查第三輪寫完；手感第 4 批「字與詞」還沒開

> 產出時間：2026-11-01 06:03
> 接續上一份（02:39 手感審查第二輪，含 04:30 後補）：.vibe/handoff/archive/2026-11-01-0239.md
> 分支 master，最後 commit 64bc0ab。工作區乾淨。沒推遠端、沒打 tag。

## ✅ 這次完成了什麼

- 查清桌面捷徑還是舊 D 圖示的原因：本機裝的是 7/12 的 v1.0.0（`%LOCALAPPDATA%\Distil\distil-desktop.exe`），筍記 icon 在 v1.1.7 就有了。沒有程式問題。
- 改名 A 案 commit b6f295c：`tauri.conf.json` 的 `productName` 改「筍記」、加 `mainBinaryName: "Distil"`（exe 維持 Distil.exe）、`bundle.windows.nsis.installerHooks` 指到新檔 `desktop/src-tauri/nsis/hooks.nsh`。
- `hooks.nsh` 的 `NSIS_HOOK_PREINSTALL`：讀 `HKCU\...\Uninstall\Distil` 的 InstallLocation，資料夾名是 Distil 且有 uninstall.exe 才靜默跑舊解除安裝、清目錄、刪鍵。用 Tauri 自帶的 makensis（`%LOCALAPPDATA%\tauri\NSIS`）包進最小測試安裝檔編譯過，exit 0。從 Tauri CLI 2.12.4 二進位抓出模板確認：解除安裝鍵確實是 `${PRODUCTNAME}`，FileFunc 與 MUI2（帶 LogicLib）都有引入。
- `desktop/ui/loading.html` splash 加 `prefers-color-scheme: dark`，數值抄 globals.css 的夜筍色。
- README、docs/INSTALL.md、docs/RELEASE.md 的安裝檔名改成 `筍記_x.x.x_*`；RELEASE.md 新增一節「改名 Distil → 筍記（v1.1.8 起）：動了什麼、要盯什麼」。MSIX manifest 的 Description 改「筍記（原 Distil）」，identity.json 沒動。
- 一致性審查第三輪 commit 64bc0ab：`.uiux-win/一致性審查-2026-11-01.md`，C1～C10 十處不一致（附 grep 證據、改法、大小）與併批建議。
- 記憶：`~/.claude/projects/E--AI-NOTE/memory/project_rename_sunji.md`。

## 🚧 還沒做完 / 待決定

- **v1.1.8 沒出**。多米 06:00 說先不出版。README／INSTALL 已寫「從 v1.1.8 起」，下一版必須是 1.1.8，而且是第一次出 CJK 檔名的版本，CI 沒跑過。
- hook 沒在一台裝著舊 Distil 的機器上實跑過。多米這台就是 v1.0.0，v1.1.8 裝一次就是測試。
- C10 待多米決定：`/clusters`（叢集透明化）全站零入口，只能打網址。加到設定頁進階區，或刪頁。
- 手感第 4 批、第 5 批沒開（見下一步）。
- 上一份的待實機、待量、閘門狀態全部沿用：拖 .md 進格子（#51）、文字大小 125%、系統深淺色即時切、release 啟動白幀、夜筍每顆鈕滑過（#43、#61）、問問串流跟捲（#32）、文章頁打字版面跳不跳（#28）；最差機器要量 #52、#56、#57；閘門 1「成功的感覺」空、閘門 2 方向 A 未測先選、閘門 3 未開、閘門 4 三條待回。
- `docs/lessons_learned.md` 要不要補「隨機埠讓 localStorage 歸零」：多米沒點頭，沒加。

## 📌 關鍵決策（這次定下來的，下次別再爭論）

- 多米 2026-11-01 06:00：改名走 **A 案**（productName 筍記、exe 留 Distil）。B 案（productName "Sunji"）只當 CI 在 NSIS 階段因中文名炸掉時的退路。C 案（維持 Distil）否決。
- `identifier`（org.domyweb.distil）不動：單一實例鎖與視窗狀態外掛的 key。MSIX `identity.json` 的 displayName 不動：Store 保留名，要改得先在 Partner Center 保留「筍記」。
- 一致性審查的 10 條不另開批次：C1 頁標題、C2 字級、C3 h2、C7 省略號、C9 空狀態文案併進**第 4 批**；C6 對話框 primitive、C10 併進**第 5 批**；C4 按鈕歸位、C5 inline style 碰到一頁收一頁。
- C7 省略號選「⋯」（splash 已用），sed 全換。C2 字級階建議 11／13／15／17／22／32，跟 #53 的 `--lh-read` 一起放 tokens。
- 上一份沿用：留 Tauri 逐項補；收成頁方向 A；給別人用、核心動詞「種」、副任務、存在感第 1 級；詞彙用「文章」不用「草稿」；刪除走延後刪＋復原。

## 📂 下個會話最重要的檔案

- `.uiux-win/一致性審查-2026-11-01.md` ← C1～C10 的證據與改法，第 4、5 批要併進去的東西
- `.uiux-win/改法評估-2026-11-01.md` 第二節 ← 第 4 批、第 5 批原本的清單
- `.uiux-win/審查紀錄.md:104` ← 第二輪 42 條；`:228` 起是改法進度
- `.uiux-win/04-互動/參數表-暫定.md` ← 改程式照這裡填值
- `docs/RELEASE.md` 「改名 Distil → 筍記」那節 ← 出 v1.1.8 要盯的三件事
- `desktop/src-tauri/nsis/hooks.nsh`、`desktop/src-tauri/tauri.conf.json` ← 改名的兩個檔
- 第 4 批會動到：`frontend/app/globals.css`、`frontend/app/*/page.tsx`（13 個 h1）、`frontend/components/ui/Icon.tsx`、`frontend/components/notes/NoteDetailModal.tsx`、`.uiux-win/05-設計代號/詞彙表-暫定.md`

## ⏭️ 下一步從哪繼續

1. `git status`、`ls -lt .uiux-win/`，確認工作區乾淨、沒有別的 session 在寫。
2. 第 4 批「字與詞」一個 commit，順序：
   - globals.css 先定 token：`.page-title`／`.section-title`／`.panel-title`（C1、C3）、字級階 `--fs-*`（C2）、`--lh-read`／`--lh-ui` 填現值（#53）。
   - 13 個 h1 與 11 種 h2 換成那三個 class；問問頁補一個 h1。
   - sed：省略號全換「⋯」（C7）；「草稿」→「文章」全站換詞，程式內部 `draft` 不動（#39，對照詞彙表）。
   - #40 筆記面板狀態列只留「連結 N 則 · N 字」；#59 `Icon.tsx` 補 pdf／text／youtube／image／podcast／key／smart_toy／build／title／arrow_outward 並把 key 型別化。
   - 20 處空狀態文案照「一句現況＋一句下一步」改（C9）。
3. 第 5 批零碎：新 `components/ui/Dialog.tsx`（遮罩、`var(--z-modal)`、`useEscape()`、焦點鎖定、`role=dialog`），六處改用（C6）；再做 #61、#41、#36、#33、#31、#55、#50、#37、#29；#30 的 7 處 confirm 改延後刪＋復原單獨 commit；C10 先問多米。
4. 每批：`cd frontend && npx tsc --noEmit`；dev server 用 `.claude/launch.json`，別在 dev server 開著時跑 `next build`；一批一個 commit。
5. 多米說要出版時：照 `docs/RELEASE.md` 四步打 v1.1.8，盯那節的三件事（CI NSIS 階段、Release 資產中文檔名、舊機裝完只剩一顆捷徑且筆記還在）。炸了就退 B 案。

## 🗑️ 這次會話的雜訊（下次別重新討論）

- 「icon 是不是沒改」已破案：程式早改了，是本機沒裝新版。別再查 icons 資料夾。
- 改名三案的優劣已比完，多米選了 A，別再列。
- 第 3 批 Toaster 一開始看起來是未提交的工作區變更，其實 05:34 已由另一個 session 提交（e0cb880、c82afa5）；git status 快照會過時，動手前自己再跑一次。
- 本機找不到 cargo tauri；Tauri CLI 在 npx 快取（`%LOCALAPPDATA%\npm-cache\_npx\81a0b12969b730e4`），makensis 在 `%LOCALAPPDATA%\tauri\NSIS`。要驗 NSIS 語法用這兩個就夠，不用整包 build。
- 全站零 inline svg、圓角集中三檔、toast 已一套、焦點與 hover token 已有：這幾項查過是一致的，不用再掃。
