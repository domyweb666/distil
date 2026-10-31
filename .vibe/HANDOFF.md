# Handoff：筍記 Windows 手感審查第二輪——殼層 10 項、第 1 批（8 條）、第 2 批（6 條）、第 3 批（6 條）已做完，下一個會話從第 4 批「字與詞」開始

> 產出時間：2026-11-01 02:39
> 接續上一份（2026-07-05 自動生成提速）：.vibe/handoff/archive/2026-07-05-1608.md
> 分支 master，最後 commit ccaec53（11/01 手感第 1 批）。下面「這次完成了什麼」是 02:39 審查線寫的；之後同一天又做了兩件事，見最上面的「11/01 04:30 後補」。

## 📌 11/01 04:30 後補（比下面的內容新）

- 殼層 10 項在另一個 session 做完合進 master（879108c、9f80a92、3be6861、8b28570、fc664bb，merge f82854b）：固定埠 8710＋色調與問問對話搬後端、`.disable_drag_drop_handler()`、`.visible(false)` 防白幀、user-select、F5／Ctrl+R／P／S／F 攔截、zoom 熱鍵關、文字大小跟系統、深淺色三選一。42 條裡 #25、#62、#63、#64 因此已修，#51 已加但待發行版實拖。
- 手感第 1 批 commit ccaec53：#24/#49 格子預設展開＋進頁聚焦、#26 草稿存 sessionStorage、#27 橫幅 404 路徑、#38 `lib/kbd.ts` 快捷鍵字樣、#44 焦點框去 radius、#45 輸入框容器掛 `.field`、#54 字型接 next/font 變數。dev server 用 JS 驗過。
- 手感第 2 批（五種狀態）：#42 按下態、#43 `--hover`／`--pressed` token＋六種清單列改 `.row`＋35 處 `hover:bg-black/5` 換 `.ui-hover`、#34 z-index 階梯變數、#35 scrollbar-gutter、#47 `lib/escapeStack.ts`、#48 `.ui-hit` 點擊範圍。
- 手感第 3 批（回饋系統，e0cb880）：#60/#65 `lib/toast.ts`＋`Toaster.tsx` 一套 toast（ToastStack 刪了）、#58 背景事件不彈、#28 文章頁頁尾拿掉、#32 問問跟捲＋焦點、#46 筆記面板 dialog＋焦點鎖定。
- 剩 14 條怎麼分、哪四處不照文檔數字做，寫在 `.uiux-win/改法評估-2026-11-01.md`。
- 多米已勾完技術選型六項（全「補」）。下面第 3、4、5 步已過時，直接看「下一步從哪繼續」的新版。
> 同一天還有另一個 session（Domi Windows skill UI/UX，02:01–02:15）在同一資料夾跑 feel 線，多米在那邊定了「留 Tauri 逐項補」。開工前先 `ls -lt .uiux-win/04-互動`，確認沒人在寫。

## ✅ 這次完成了什麼

- 走 `domi-windows-control` 分流，跑審查線第二輪（手感層），依暫定卡；把 frontend/ 全部頁面與元件、desktop/src-tauri/main.rs、chrome-extension/background.js 讀完；dev server 在 Claude 桌面 app 的瀏覽器窗格用 JS 量存在性數值（毫秒數全部量不到，窗格是隱藏分頁）。
- 寫進 `.uiux-win/審查紀錄.md`「2026-11-01｜第二輪（手感層）」：問題 #24～#65 共 42 條（每條附檔案行號、環境、章號、嚴重度、改法）、先修三組、改法總表 A–G 七批、待驗 13 項、自我糾錯。
- `.uiux-win/04-互動/參數表-暫定.md` 追加附錄 A–I：回應預算、五種狀態、動畫時長與曲線、點擊範圍、鍵盤、版面穩定、文字回饋、閱讀節奏、桌面殼，全部標待調。
- `.uiux-win/04-互動/互動測試紀錄.md` 追加第 0 輪補充（窗格量到的 16 項存在性數字，不算數）、第 1 輪要加量的 5 個動作、4 組盲測對。
- `.uiux-win/04-互動/技術選型決定.md` 追加六項系統行為（固定埠、HTML5 拖檔、啟動白畫面、縮放熱鍵、預設右鍵、user-select），決定欄空著；API 名稱在本機 Tauri 2.11.5 原始碼查過。
- `.uiux-win/閘門紀錄.md` 兩行、`lessons.md` 八條、`03-線框/交接.md` 一段「給 VibeRails（手感層）」。
- 處理雙 session 撞車：我用 Write 蓋掉了 feel 線寫的 `參數表-暫定.md` 與 `互動測試紀錄.md`，已從那個 session 的對話紀錄（`~/.claude/projects/E--AI-NOTE/41f47f24-….jsonl`）一字不差救回，我的內容改成附錄接在後面；我重複寫的 `技術選型決定-暫定.md` 刪掉。

## 🚧 還沒做完 / 待決定

- ~~程式碼一行沒改~~ → 殼層 10 項與第 1 批 8 條已做（見上面後補）。剩第 2～5 批。
- 多米要勾 `技術選型決定.md` 底部六項（補／不補／以後）。固定埠 vs 搬後端：建議兩個都做，單做一個都還有破口。
- 閘門狀態：閘門 1「成功的感覺」仍空（嚴重度全是照暫定卡打的）；閘門 2 收成頁方向 A 是「未測先選」，B、C 線框留著；閘門 3 未開（最差機器規格未填、四種輸入延遲未量、觸控那格卡上未答）；閘門 4 三條（10/31）仍待多米回。
- 待實機（發行版才驗得到）：#25 重開後色調與問問對話在不在、#51 拖 .md 進格子收不收得到、#64 F5／Ctrl+S 的 preventDefault 在 WebView2 擋不擋得住、#54 沒裝 Noto Sans TC 的機器看字。
- 待量（最差機器）：#52 點列到面板第一幀、#56 grain 與 blur 開關的每幀時間、#57 問問串流每幀時間。
- `docs/lessons_learned.md` 要不要補「隨機埠讓 localStorage 歸零」：多米沒點頭，沒加。
- 上一個會話在 Claude 桌面 app 的 preview 開了 dev server（3200、8000），可能還在跑；後端啟動時自動跑了一次 Leiden 維護（純本機，沒燒額度）。

## 📌 關鍵決策（這次定下來的，下次別再爭論）

- 多米 2026-11-01（feel 線那個 session）：**留 Tauri 逐項補**（候選 A）。這版補四項：視窗位置記憶、深色跟系統＋防閃白、文字大小跟系統、Ctrl+S／Ctrl+P／F5／Ctrl+F 攔截。以後：可重新啟動、對比主題 forced-colors、跳躍清單。不補：CSS blur 退化、檔案關聯。延遲門檻：單次動作 100 ms 內有第一幀。原型留用（現有 Capture 加調整面板與量尺）。
- 多米 2026-11-01：收成頁方向 **A 格子在頂**（未測先選，閘門 2 不算過）。
- 10/31 定的沿用：給別人用、核心動詞「種」、副任務、存在感第 1 級、Ctrl+N 留著、詞彙用「文章」不用「草稿」、刪除用延後刪＋復原不用確認框。
- 審查線這輪定的做事順序：**C（五種狀態 token）要先於 D、E**（它們都吃 C 的 token）；A、B 可同時開工；G 先在最差機器量了再動。
- 三個前提事實（都量過或從程式確認）：全站零個 `:active`；字型寫字面名稱「Noto Sans TC」，next/font 的字從沒被載入；桌面版每次啟動隨機埠，localStorage 跟著歸零。
- 改名改成就地編輯，不用 `window.prompt`（#30）；`/drafts/<id>` 這條路不存在，橫幅要改 `/drafts#<id>`（#27）。

## 📂 下個會話最重要的檔案

- `.uiux-win/審查紀錄.md:104` ← 2026-11-01 那一節：清單、先修三組、改法總表（批次與檔案）、待驗
- `.uiux-win/04-互動/參數表-暫定.md` ← 附錄 A–I 的數值（改程式時照這裡填值）
- `.uiux-win/04-互動/技術選型決定.md` ← 多米已勾四項＋審查線新增六項待勾
- `.uiux-win/04-互動/原型規格-暫定.md` ← feel 線寫的格子原型規格 11 條（第 6 條 localStorage 草稿要配合固定埠才有用）
- `.uiux-win/04-互動/互動測試紀錄.md` ← 第 1 輪要量什麼、記錄表
- `.uiux-win/閘門紀錄.md`、`.uiux-win/lessons.md`（最後八條是這輪的）
- 程式（批次 A、B 會動到）：`frontend/components/home/Capture.tsx`、`frontend/app/harvest/page.tsx`、`frontend/components/layout/AppShell.tsx`、`frontend/app/globals.css`、`frontend/components/home/ArticleReadyBanner.tsx`、`frontend/lib/hooks/useNotifications.ts`、`frontend/components/notes/NoteDetailModal.tsx`、`frontend/app/books/page.tsx`、`desktop/src-tauri/src/main.rs`

## ⏭️ 下一步從哪繼續

1. 讀 `.uiux-win/改法評估-2026-11-01.md` 第二節，第 4 批「字與詞」：#39 草稿→文章全站換詞（程式內部 draft 不動；對照 `05-設計代號/詞彙表-暫定.md`）、#40 筆記面板狀態列只留「連結 N 則 · N 字」、#59 `Icon.tsx` 對照表補 pdf／text／youtube／image／podcast／key／smart_toy／build／title／arrow_outward 並把 key 做成型別、#53 只定 `--lh-read`／`--lh-ui` 兩個 token 填現值不改數字。
2. 第 5 批零碎：#61、#41、#36、#33、#31、#55、#50、#37、#29、#30（#30 的 7 處 confirm 要改延後刪＋復原，單獨一個 commit）；順手把 `clusters/page.tsx` 與 `AnalysisDiagnostic.tsx` 的 toast 換成 `toast()`。
3. `ls -lt .uiux-win/`，確認沒有別的 session 正在寫；要寫任何 `.uiux-win` 檔一律先讀再追加。
4. 每批：`cd frontend && npx tsc --noEmit`，dev server 用 `.claude/launch.json` 的 frontend／backend，別在 dev server 開著時跑 `next build`；一批一個 commit。
5. 新的約定：任何訊息用 `toast(msg, { tone, action, duration, key })`（`lib/toast.ts`），不要再在頁面裡自己擺 fixed div；清單列用 `.row`、可滑過的鈕用 `.ui-hover`（inline 底色寫 `backgroundColor`）、小圖示鈕加 `.ui-hit`、層級用 `var(--z-*)`、Escape 用 `useEscape()`。
6. 多米在發行版要驗的：拖 .md 進格子（#51）、Windows 文字大小 125%、系統深淺色即時切、release 啟動白幀、夜筍下每顆鈕的滑過（#43、#61）、問問長回答串流跟不跟捲（#32）、文章頁打字時版面還跳不跳（#28）。

## 🗑️ 這次會話的雜訊（下次別重新討論）

- 瀏覽器窗格是隱藏分頁時 `requestAnimationFrame` 不跑，用 rAF 計時會卡到逾時；Ctrl 組合鍵會被窗格吃掉。窗格數字只當存在性證據。
- 「要不要換 WinUI」多米已定留 Tauri，別再列優劣。
- 後端 `/search` 是純資料庫查詢、零 API 費；debounce 是省 CPU 不是省錢。
- 後端啟動時的 Leiden 維護（log 裡 3170 則 fallback 進度）是本機計算，沒燒 LLM 額度。
- `.uiux-win/lessons.md` 最後一條：同一資料夾兩個 session 撞車的教訓，寫前 `ls -lt`。
