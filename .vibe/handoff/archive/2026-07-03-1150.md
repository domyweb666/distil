# Handoff：Leiden 3c 全套完備 + 兩個真 bug（時區顯示、舊產線漏未關）已修，但 Leiden 大配對生成 60% 失敗率未解，中斷等修根因

> 產出時間：2026-07-03 11:50
> 前一會話最後狀態，給下一個會話接續用。上一份在 .vibe/handoff/archive/2026-07-02-0420.md（風格潤稿，另一條獨立線）

## ⚠️ 最重要：下一步從這裡開始

**Leiden 全量生成被使用者主動中斷，卡在「大配對生成失敗率 60%」還沒修**。下一步：

1. 讀這份 handoff + memory 的 `project_leiden_clustering_poc.md`（有完整根因分析）
2. **決定修法**（兩個選項，都還沒做）：
   - (a) `leiden_draft.py` 生成失敗時自動降階重試（word_max 砍半或砍 `MAX_NOTES_IN_PROMPT` 重試一次）
   - (b) 把 Leiden 生成改走 `ai_mode=api`，繞開 CLI 單 turn 限制（改動面更大，之前只有小批測試過 API 模式）
3. 修完先在**已知失敗的 3 個配對**驗證：`(0,1)` 443則、`(3,5)` 365則、`(2,0)` 350則——這三個目前 DB 裡完全沒有草稿（失敗不寫入，去重機制不會擋，重跑會自動再抓到）
4. 確認修好後才恢復全量：`leiden_draft_trigger.py --apply`（無 `--limit`，剩 106 個配對）

## ✅ 這次完成了什麼

- **Leiden 3c 兩個真 bug 修完**（`d4e52da`）：子題定址從 `subtopic_idx` 單鍵改 `(domain_idx, subtopic_idx)` 複合鍵（修碰撞，實測抓到 subtopic #6 橫跨 7 領域 348 則的極端案例）；article 完成後補接 gap/contradiction/跨領域 insight 接力鏈
- **子題命名撞名修復已併回**（`c1df14e`，另一個背景會話做的）：命名改配對定址 + 撞名自動去重進正式流程
- **風格潤稿功能端到端實測通過**：貼樣本訓練 → 潤飾草稿 → 來源區塊/註腳/版本還原全部驗證 OK；過程中抓到 `run_once` 對 SDK init timeout 沒有重試（`1557c61` 修：加 2 次退避重試）
- **全專案優化健檢**：5 個並行 agent 掃 AI pipeline/worker/API-DB/前端/工程健康度，82 條發現去重驗證後留 38 條，寫在 `docs/optimization_audit_2026-07-02.md`。挑 3 個 P0 修了：
  - 草稿清單無分頁+全文回傳 → 改分頁 + 200字 preview（`a8d8e7c`/`f03a2d8`）
  - gap/contradiction 完成不發 SSE 通知（縮排 bug）→ 修（`509165d`/`7857b3a`）
  - 舊質心路徑落日開關 `legacy_draft_auto_trigger`（`21c6204`，使用者自己做的）
- **舊產線落日補完**（`43ee2c5`）：發現 `legacy_draft_auto_trigger=False` 只擋了背景 worker 自動觸發，還有兩條漏未擋——`/drafts/generate-analysis` 端點（使用者開分析頁會批次補生成）、article 完成後的自動接力鏈（不管誰觸發都會接 gap/contradiction/insight）。兩條都補上 flag 檢查
- **修了一個全域時區顯示 bug**（`c41bc2c`）：後端 `datetime.utcnow().isoformat()` 沒帶時區標記，JS `new Date()` 遇到無標記字串當本地時間解析，導致全站（草稿/筆記/整合頁）時間顯示統一少 8 小時。新增 `frontend/lib/time.ts` 的 `parseUTC()`，四個呼叫點都改用它
- **Leiden 小批量生成跑了一輪**：5 個最大配對（350-478則）裡只成功 2 個（478、407則），**3 個失敗（443、365、350則）**，同一個舊坑「CLI 單 turn 塞爆」（`Reached maximum number of turns (1)`）。失敗跟筆記數沒有單調關係（478成功、443卻失敗）→ 問題是內容發散度，不是純筆記數能預先篩掉的

## 🐞 這次踩到的一個操作坑（教訓已寫進 commit，別重演）

**`run_dev.py` 用 uvicorn `--reload`，`Start-Process` 拿到的 PID 是外層 reloader，不是真正監聽 port 的 worker子進程。** 用那個 PID kill 不會真的換掉舊 code。曾因此在驗證「舊產線落日補完」修復時，打到還沒重啟成功的舊 code，一次誤觸發 578 個舊路徑分析生成任務（因 semaphore 限流最終只有 4 篇完成才被我抓到並補砍掉真正的進程，損失可控）。**往後重啟一律用 `Get-NetTCPConnection -LocalPort 8000 -State Listen` 找真正的 PID 再 kill**，不要相信 `Start-Process` 回傳值。

## 📌 關鍵決策（這次定下來的，下次別再爭論）

- word_max 維持 `min(10000, 1000+280*n)`（上個會話定案 A，這次重申，不要拿掉上限）
- Leiden 草稿 marker 統一 `leiden-{domain}-sub-{sub}`，舊格式 `leiden-sub-{sub}` 視為整子題已生（保留舊樣本不重生）
- 去重只認 `draft_type='article'`，insight 的 peer marker 不算「已生成」
- `legacy_draft_auto_trigger=False` 要擋住的是「自動/背景批次」觸發，**手動 `/drafts/generate` 按鈕故意留著**（使用者明確按下的動作，跟背景默默燒資源性質不同）
- 大配對生成失敗（`(0,1)`/`(3,5)`/`(2,0)`）**不寫入 DB**，去重機制不會擋，之後重跑同一指令會自動再嘗試，不用手動記錄失敗清單

## 📂 下個會話最重要的檔案

- `backend/app/workers/tasks/leiden_draft.py` ← 3c 主體，**要修失敗重試的地方**
- `backend/scripts/leiden_draft_trigger.py` ← runner，`--apply --limit N` 小批測試、`--no-chain` 省 token
- `backend/scripts/leiden_draft_smoke.py` ← 無 LLM smoke test，11 項，改完先跑這個
- `backend/app/services/ai/claude_code_client.py` ← `run_once()`，max-turns 錯誤在這裡拋出；已有 SDK init timeout 重試範本可以照抄改成 max-turns 重試
- `backend/app/services/ai/llm_prompts.py` ← `_length_hints()`，word_max/MAX_NOTES_IN_PROMPT 邏輯
- `docs/optimization_audit_2026-07-02.md` ← 完整健檢報告，P0 做完了，P1（前端 graph O(n²)、草稿清單無虛擬化等）跟 P2/P3 都還沒動
- `frontend/lib/time.ts` ← 新增的 `parseUTC()`，之後任何顯示後端時間戳的地方都要用這個包一層
- `~/.claude/projects/E--AI-NOTE/memory/project_leiden_clustering_poc.md` ← 最權威的 Leiden 進度紀錄，這次的三個失敗案例跟 60% 失敗率細節都該補進去

## ⚠️ 注意：有並行工作，先看過再動

這個會話進行的同時，**有另一個 session（可能是你自己或使用者）在 07-03 05:19-08:03 之間推了 5 個 commit**，跟這次的優化健檢有重疊：
- `13bcae1` perf(db+api): 批查連結數修 N+1（**正是 audit 報告 #6 提的問題，已經被修掉了**）、search 回 preview、SSE 佇列滿改丟舊事件、init_db 兜底索引
- `0a7604a` perf(drafts): draft prompt 加總字數預算 `draft_total_chars_budget`(60k)
- `ef55c64` perf(frontend): SSE-first 更新 + 指數退避 + drafts listAll 平行抓頁
- `b2477b5` docs(lessons): alembic 檔存在但沒跑過的坑
- `19e3731`/`f54a573`/`28b1b23`：`/notes?id=` 深連結自動開 modal + Strict Mode 修復

**下個會話動優化健檢清單前，先重新確認 `docs/optimization_audit_2026-07-02.md` 裡哪些項目已經被這批並行 commit 處理掉了**，不要重複修。

## ⏭️ 下一步從哪繼續

1. 讀這份 handoff + `project_leiden_clustering_poc.md`
2. 確認 backend 還活著：`curl -s http://127.0.0.1:8000/health`；沒活就用 PowerShell `Start-Process` 起、然後用 `Get-NetTCPConnection -LocalPort 8000` 確認真正的 PID
3. 決定 Leiden 大配對失敗的修法（自動降階重試 vs 改 API 模式），跟使用者確認方向
4. 動 `leiden_draft.py` 前先 git commit 備份（CLAUDE.md 規則1），改完跑 `leiden_draft_smoke.py`
5. 針對 `(0,1)`/`(3,5)`/`(2,0)` 三個已知失敗配對驗證修復生效
6. 確認 OK 後恢復全量：`leiden_draft_trigger.py --apply`（106 個配對剩餘，預估耗時見下方雜訊區）
7. 順手決定：孵化事件中誤生的 4 篇舊路徑草稿（2缺漏+1矛盾+1洞察）要不要刪

## 🗑️ 這次會話的雜訊（下次別重新討論）

- 全量生成時間估算（~45-50小時，111配對）——這數字建立在「沒有失敗重試」的假設上，一旦加上重試邏輯會改變，不用糾結原估算的精確度，等修完根因重新估
- 一度以為失敗率該用筆記數門檻預先篩掉（例如只做 <300則的），後來發現失敗跟筆記數沒有單調關係（478成功但443失敗），這條路線已經否決，別再往這個方向想
- Docker/backend/frontend 環境狀態：Docker postgres+redis 長時間運行中（穩定）；backend 現在跑的是修復後的最新 code（PID 見上方教訓段的正確查詢法，不要用固定數字，因為每次重啟都變）；frontend port 3200（3000 被系統保留，這是刻意設計不是 bug）
