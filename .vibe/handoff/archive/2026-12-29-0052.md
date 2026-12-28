# Handoff：語意引擎可選 OpenAI／本機 gte，程式寫完並在副本實跑過，剩打包、文件與收尾

> 產出時間：2026-12-29 00:52
> 分支 master，還原點 854153e。**以下改動全部未 commit**，沒有 push。測試用的前後端已關。

## ✅ 這次完成了什麼

- 評估報告 `docs/local_embedding_evaluation_2026-12-28.md`（已 commit）：gte 與 OpenAI 在相關筆記、分群、草稿盲評都看不出差別。
- 後端：
  - `backend/app/services/ai/local_embedder.py`：gte 下載（釘版本、續傳、SHA-256）、推論、閒置 5 分鐘卸載。
  - `backend/app/services/ai/embedding_switch.py`：全庫背景重算後單一交易切換；舊向量存 `note_vectors` 表，換回去只補差異；`engine_gate` 讓 Stage 2、重驗、問問、主題寫作期間不會被換引擎；重開程式會接續。
  - `backend/app/api/v1/embedding.py`：狀態、下載、切換 API。
  - 門檻依引擎分開存，本機用 `<key>_local`（`config.py` 的 `_vector_setting`）。啟動時以筆記庫向量維度決定引擎。
- 前端：`frontend/app/settings/EmbeddingEngine.tsx`、設定頁金鑰卡、首頁引導卡（`SetupBanner.tsx`）。
- 測試 334 → 348 全過，tsc 過。專案沒裝 eslint，lint 沒跑。
- 用 600 則副本、真模型、真畫面實跑 OpenAI → 本機：約 1.5 分鐘完成，向量全換、舊向量有存底、173 條連結都在、後端沒有錯誤。正式資料庫與 config 沒動過。

## 🚧 還沒做完

- requirements 與 PyInstaller spec 已改，但**沒有實際打包驗證**。
- README、INSTALL、tuning、design 還寫著 OpenAI 金鑰必填。
- 真的從 Hugging Face 下載模型沒在 app 裡跑過（單元測試用假伺服器；實跑時檔案是手動放的）。
- 本機 → OpenAI 換回去只有單元測試，沒實跑（測試環境是假金鑰）。
- 新使用者流程（空的庫、沒金鑰、首頁引導卡 → 下載 → 筆記接起來）沒看過畫面。
- Mac、8 GB 記憶體電腦沒測。`tauri.conf.json` 最低版本仍是 10.15，本機模型要 macOS 13（舊系統會停用本機選項）。
- 多米的盲選還沒交：5 對草稿＋30 組配對，題目與答案在共用筆記資料夾的 `blind_test.html`、`blind_test_answer_key.json`。多米貼回結果後再對答案，之前不要透露。

## 📌 關鍵決策（下次別再爭論）

- 同一個庫只用一種引擎，以庫裡的向量維度為準，不信 config。
- 沒金鑰的新使用者預設本機；多米現有的庫維持 OpenAI，不自動切換。
- 模型由使用者按了才下載，不包進安裝檔。
- 換引擎不動連結、Leiden、`linking_version`，所以不花 Claude 額度，也不會讓現有相關筆記大洗牌（之前對多米說會洗牌，指的是重新找連結的情況，要更正）。
- 不選 e5（品質較差）、不選 Qwen3（太慢）。

## 📂 下個會話最重要的檔案

- `backend/app/services/ai/embedding_switch.py`、`local_embedder.py`、`embedder.py`
- `backend/tests/test_embedding_engine.py`
- `frontend/app/settings/EmbeddingEngine.tsx`
- `backend/desktop/ainote-backend.spec`、`docs/RELEASE.md`

## ⏭️ 下一步從哪繼續

1. `git status` 確認改動還在，跑 `cd backend && .venv/Scripts/python -X utf8 -m pytest tests/ -q`（應為 348 passed）。
2. 先做工作包 A，再平行做 B、C。
3. 隔離測試法：把 `USERPROFILE` 指到暫存資料夾再跑 `run_desktop.py 8000`，config、資料庫、模型都會落在那裡。上次的在 `C:/Users/fcharlie/AppData/Local/Temp/claude/s/279452927513/scratchpad/home`（可能已被清掉）。啟動前先印 `CONFIG_FILE` 確認不是正式的。

## 🧩 剩下的工作

- [ ] A：commit 目前改動｜只加本次檔案，測試綠｜無新改動｜無
- [ ] B：驗證打包｜凍結後的程式能載入 onnxruntime 與 tokenizers 並算出 768 維向量，記下實際大小｜backend/desktop/ainote-backend.spec｜A
- [ ] C：文件｜README、docs/INSTALL.md、docs/tuning.md、docs/design.md 寫明兩個引擎、門檻表、`note_vectors`｜該四檔（先讀去 AI 味規則）｜A
- [ ] D：新使用者流程實跑｜空庫、無金鑰、真的下載 357 MB、丟兩三則筆記後算出向量，截圖確認｜視問題修｜A
- [ ] E：code review 一輪｜重點看切換的交易、閘門、取消與重啟接續｜視問題修｜A
- [ ] F：收尾報告給多米，列出 Mac 與低階電腦未測｜無｜B、C、D、E

## 🗑️ 雜訊

- 第一版 5 個主題的草稿盲評偏 OpenAI，加測到 11 個後拉平，不用再討論。
- 筍記 config 裡存的 Anthropic 金鑰已失效（401），多米走訂閱，不影響。
