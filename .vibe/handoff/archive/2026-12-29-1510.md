# Handoff：v1.4.0 已出版（支援對話＋v1.3.1 全部內容）

> 產出時間：2026-12-29
> 分支 master 已 push；v1.3.1、v1.4.0 都在 12/29 發佈。support-chat 已合併，worktree 還在。

## ✅ 完成

- 功能 db28dd4、文件 0f44555、審查修正 d283ada（換引擎競態、寫檔失敗、匯入備份混維度、空轉、等待時卡住問問等 11 項），之後再補續傳進度與設定頁更新。
- 測試 367 全過，tsc 過。
- 凍結版：dist 562 MB（本機引擎約 +42 MB），向量與 dev 逐位元相同。
- 凍結版從空庫實跑：真下載 357 MB、取消後續傳、丟筆記、先丟筆記再下載、重開、模型損壞、匯入 768 維備份，都通過。

## 🚧 沒驗到

- 本機 → OpenAI 換回去沒用真金鑰跑過，只有單元測試。
- 問問的完整回答（隔離環境沒登入 Claude）、Tauri 安裝檔、沒裝開發工具的乾淨 Windows。
- Mac、8 GB 記憶體電腦。`tauri.conf.json` 最低版本仍是 10.15，本機模型要 macOS 13。

## 🧩 等多米決定

- [x] 「吃」被存成「喫」的程式已修：`text_cleaner.to_traditional` 三處共用，只轉含簡體字的行；去重鍵升 v3，下次啟動自動重算（副本 6.9 秒）。
- [x] 舊筆記已改回（12/29 02:46）：826 則筆記、176 篇文章；曾國藩日記引文的「喫煙」保留（筆記 7beeaa01、10355eba，文章 ab42f9b0、ba1185d8、931e2596）。備份 `~/.ainote/data/ainote.bak-oldchars-20261229.db`。
- [x] 文章裡其他錯字也改完（59 篇）；「麪」有 14 則筆記先前誤換成「麵」，已更正為「面」。第二份備份 `ainote.bak-drafts-20261229.db`。
- [ ] 沒改的：文章歷史版本、6 章書、2 條連結說明、1 則對話。
- [ ] 多米裝 v1.4.0 實測（這台電腦還是 1.1.8）；Mac 找實機開一次。
- [ ] **官網更新已推上 main、還沒上線**（domyweb `a9dfacb`，下載頁改 v1.4.0、隱私權頁補本機模型）。部署 run 52470363768 沒開始，GitHub 訊息：`an Actions budget is preventing further use`。R2 的 `Sunji_1.4.0_x64-setup.exe`、`Sunji_1.4.0_aarch64.dmg` 已上傳，雜湊與 Release 一致。
  - 路一：多米調高 Actions 預算或等額度重置，再跑 `gh run rerun 52470363768 -R domyweb666/domyweb`。
  - 路二：多米同意後從本機部署。工作副本 `E:/domyweb-main/.claude/worktrees/sunji-140`（已 npm ci、.env 已複製），先 fetch 並對齊 origin/main，照 deploy.yml 的 build 與 smoke 做完再 `wrangler deploy`。
  - 上線後查 https://domyweb.org/tools/sunji/ 有沒有 v1.4.0、隱私權頁日期是不是 12 月 29 日。
- [ ] 官網的筍記圖示還是舊的藍綠色（`public/tools/app-icons/sunji.svg`），app 已換竹綠新 logo，要不要換問多米。
- [x] 種下頁搜尋框與新手教學文案已改成只比對關鍵字。
- [x] `CLAUDE.md` 過時的兩行已更新。
- [ ] 盲選：5 對草稿＋30 組配對還沒交，題目與答案在共用筆記資料夾的 `blind_test.html`、`blind_test_answer_key.json`。多米貼回結果前不要透露答案。

## 📌 關鍵決策（別再爭論）

- 同一個庫只用一種引擎，以庫裡的向量維度為準，不信 config。
- 沒金鑰的新使用者預設本機；多米現有的庫維持 OpenAI，不自動切換。
- 模型由使用者按了才下載，不包進安裝檔。
- 換引擎不動連結、Leiden、`linking_version`，不花 Claude 額度。
- 不選 e5、Qwen3。

## 已知行為

- 匯入備份會等進行中的長工作（Stage 2、連結重驗）結束，最壞約 30 分鐘，畫面只顯示匯入中。
- 隔離測試法：`USERPROFILE` 與 `HOME` 指到暫存夾再啟動，埠以 `AINOTE_READY port=` 為準。

## ⏭️ 下一步從哪繼續

1. 先問多米官網部署走路一還是路二，做完確認線上內容。
2. 其餘都是等多米的事：裝 v1.4.0 實測、盲選結果、官網圖示。
