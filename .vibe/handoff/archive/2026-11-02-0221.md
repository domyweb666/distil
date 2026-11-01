# Handoff：v1.1.8 正式出版（Win＋Mac 公證過）、README 重寫＋14 張新截圖、字型改 fontsource、修「連結 0 則」

> 產出時間：2026-11-02 02:21
> 接續上一份（2026-11-02 00:36）：.vibe/handoff/archive/2026-11-02-0036.md
> 分支 master，最後 commit d3c12df（之後只有這份 handoff）。本機與遠端同步，工作區乾淨。

## ✅ 這次完成了什麼

- 推了上一輪留在本機的 7 個 commit，打 tag 正式出 v1.1.8。tag 後來重打在 a56a96b（多米同意），Release：https://github.com/domyweb666/distil/releases/tag/v1.1.8
  - `Sunji_1.1.8_x64-setup.exe`（130 MB）、`Sunji_1.1.8_aarch64.dmg`（170 MB）
  - Mac 公證 `Accepted`，簽章後 /health 實測 200
- 發現 GitHub Release 會把附件檔名的中文直接刪掉（變成 `_1.1.8_x64-setup.exe`）。release.yml 加「Copy installer to ASCII filename」步驟，改掛 `Sunji_x.x.x_…`；README／INSTALL／RELEASE 的檔名同步 7124f5e。
- Mac job 連兩次掛在 next/font/google 抓 Noto TC（Google 回沒副檔名的網址，loader 解析 null）。字型改用 npm 的 `@fontsource-variable/*` a56a96b：layout.tsx 匯入，家族名放 globals.css 的 `:root`（變數名照舊 `--font-*`）。匯出字型檔仍是 229 個、11 MB。
- 順帶修回 `.font-mono`：2dc1b18 之後 body 上的 `--font-jetbrains-mono` 是空的，小標籤（引用 N 則、3 個月前、Enter 送出）一直退回一般字，現在等寬字回來了。
- README 重寫 48a8036：逐頁導覽（收成、種下、長出、文章、書、問問、主題寫作、寫作風格）、筆記流程、匯入、設定外觀、安裝、資料位置、原始碼、架構。截圖 14 張 1440×900，用多米真實資料，在 `docs/screenshots/`。
- 修「連結 0 則」d3c12df：`GET /notes/{id}` 原本沒數連結、永遠回 0。抽出 `_connection_counts()`，清單／單篇／PATCH／normalize-text／reanalyze 共用；補 `tests/test_note_connection_count.py`。後端 270 passed。
- RELEASE.md 記下兩個坑（中文檔名被刪、next/font 在 mac runner 掛）a8db361。記憶 project_rename_sunji 已更新。

## 🚧 還沒做完 / 待決定

- **1.1.9 還沒出（多米決定先不出）**：master 上 d3c12df（連結數）還沒進任何安裝檔。等多米對全站新字體的回饋一起調完再出。
- **全站字體多米還沒實際用過**：字變大約 10–20%，等他回饋哪裡太擠、太大。這是 1.1.9 的主要內容。
- 舊機升級後「開始功能表／桌面只剩一顆筍記捷徑、`%LOCALAPPDATA%\Distil` 消失、筆記還在」：只在多米本機驗過，別台沒驗。
- 問問存了一筆對話（「我的筆記裡，關於定價有哪幾種說法？各舉一則」），是為了截圖送的，多米要的話可以刪。
- 從上一份帶過來、仍未動的：Special Elite 要不要導入；文章頁頂部工具列在 1280 寬折兩排；夜筍新角色色／對比主題／Narrator 沒實機看；待實機驗清單（刪除復原、拖 .md、125% 系統文字、深淺色即時切、啟動白幀、按下手感、問問跟捲）；閘門 1 成功的感覺空、閘門 2 新的眼睛沒測、閘門 3 最差機器沒量、閘門 4 三條待多米回、閘門 5 未開；後端 `POST /drafts/generate` 不受 `legacy_draft_auto_trigger` 擋（前端無入口，先留）。

## 📌 關鍵決策（這次定下來的，下次別再爭論）

- Release 附件英文檔名用 `Sunji_`（app 名稱、捷徑仍是筍記；exe 仍是 Distil.exe）。
- 已出的版號不再重打。1.1.8 已經掛上 Release，下一版就是 1.1.9。
- 字型一律走 fontsource 可變字體（variable 版）。不要用 next/font/google；也不要用固定字重版（字型檔會大好幾倍）。
- 出版時機：攢一批改動再出，不為單一小修出版（mac runner 10 倍計費，一輪約 150 分鐘額度）。

## 📂 下個會話最重要的檔案

- `docs/RELEASE.md` ← 出版四步、中文檔名與字型兩個新坑
- `.github/workflows/release.yml` ← 新增的 ASCII 檔名步驟
- `frontend/app/layout.tsx`、`frontend/app/globals.css`（`:root` 字型家族名、`body` 的 --font-read／--font-heading）
- `backend/app/api/v1/notes.py` ← `_connection_counts()`
- `README.md`、`docs/screenshots/`
- `desktop/src-tauri/tauri.conf.json` ← version 還是 1.1.8，出 1.1.9 要改這裡
- `.uiux-win/閘門紀錄.md` ← 五道閘門現況

## ⏭️ 下一步從哪繼續

1. `git status`、`git log --oneline -6`，確認工作區乾淨、最後是 d3c12df（或這份 handoff 的 commit）。
2. 問多米：新字體用起來哪一頁太擠、哪裡太大？有回饋就照 globals.css 的 `--fs-*` token 調（禁止 `text-[Npx]`），改完用 1024 與 1280 兩個寬度逐頁看。
3. 調完、多米點頭後出 1.1.9：改 `tauri.conf.json` version → commit → 推 master → `git tag v1.1.9 && git push origin v1.1.9` → 等 CI → 核對 Release 兩個 `Sunji_1.1.9_…` 檔名、mac log 搜 `Notarizing Finished with status Accepted`。
4. 多米沒回饋就不出版，之後的工作在閘門 2、3（找真人、找最差機器），不是程式。

## 🗑️ 這次會話的雜訊（下次別重新討論）

- Mac 字型失敗第一次以為是偶發、重跑一次才確認是固定會掛；從本機抓 Google 字體正常，本機驗不出來，不用再查。
- README 截圖是用 scratchpad 的 playwright-core 腳本（chromium-1228）拍的，腳本沒進 repo；要重拍就重寫，等 SSE 的頁面不能用 `networkidle`，要用 `load` 再等幾秒。
- 寫 README 時初稿替多米編了使用經驗與用量數字，已全部拿掉；以後寫給人看的文稿不准替他發明經歷或數據。
