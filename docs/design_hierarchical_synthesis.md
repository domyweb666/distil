# 階層式綜述設計規劃（Hierarchical Synthesis）

> 狀態：**提案（未實作）**。等使用者看過拍板再動手。
> 一句話：**底層子題文章當素材，往上合成「領域級」大文章。合成的是已蒸餾的文章、不是生筆記，所以能長而不注水。**

---

## 0. 問題背景

現況：一個 Leiden 子題筆記 ≥8 篇 → 生一篇文章。但實測子題大小極不均（中位 12、最大 478），24% 子題 >72 篇。把巨無霸子題硬塞進一篇（拉大 `MAX_NOTES`）只會注水稀釋。

正解不是把鍋子做大，是**分層煮**：

- **底層**：巨無霸子題應被切細成多個聚焦子題，各生一篇精緻短文（另一條線：聚類粒度，不在本規劃）。
- **上層（本規劃）**：把同一領域底下的多篇子題文章，合成一篇領域級長文。素材是「已煮好的菜」，組合不會糊。

比喻：不是把 478 樣生食材倒一鍋，是先煮成 15 道小菜，再組成一桌合菜。

---

## 1. 目標 / 非目標

**目標**
- 新增「領域綜述（compilation）」草稿類型，把一個領域底下的子題文章合成一篇長文。
- 長而不注水（因為素材本身已是精華）。
- 小文章更新時，大文章能偵測到自己過期。

**非目標**
- 不改 Leiden 聚類本身（子題怎麼分是另一條線）。
- 不取代子題文章（子題文章仍是底層產物，合輯是額外的上層）。
- 不追求即時同步（過期用「標記 + 使用者重生」處理，不強求自動）。

---

## 2. 接在哪：用現有的領域層

現有階層（`docs/design.md` 的資料流）：

```
Note → (Leiden 兩層分割) → domain（領域，粗）
                            └ subtopic（子題，細）→ 子題文章 draft(article)
```

`domain` 本來就是 `subtopic` 的上一層，天然就是合輯的歸屬層。新增一層產物：

```
domain → 領域綜述 draft(compilation)   ← 本規劃新增
  素材 = 該 domain 底下所有子題文章
```

**領域資料來源**（都是現成的）：
- `leiden_communities` `level='domain'` → 領域名（給標題脈絡）、`idx`。
- `leiden_assignments` → 哪些筆記屬於 `(domain_idx, subtopic_idx)`。
- 子題文章 draft：`draft_type='article'`、`cluster_ids` 帶 marker `leiden-{domain_idx}-sub-{subtopic_idx}`（見 `leiden_draft.py:_marker`）。

**找出一個領域 D 的所有子題文章**：撈 `draft_type='article'` 且 `cluster_ids` 任一元素形如 `leiden-D-sub-*` 的 draft。

---

## 3. 資料流（具體步驟）

新模組 `backend/app/workers/tasks/domain_synthesis.py`：

1. **收集**：給定 `domain_idx=D`，撈出所有子題文章 draft（上一節的查法）。
2. **門檻**：領域底下子題文章數 `< K`（例如 3）就跳過——太少不如直接看子題文章，合輯無意義。
3. **素材化（關鍵，見 §5）**：每篇子題文章**只取骨架**（標題 + 濃縮摘要 + 各小標題），不餵全文。
4. **合成**：把這些骨架餵給 `COMPILATION_PROMPT`（見 §6），請模型寫「跨子題的主線 / 脈絡 / 張力」，不是把幾篇貼一起。
5. **落庫**：新 draft，`draft_type='compilation'`，`title` = 領域名相關，`meta` 記 `source_draft_ids` + `fingerprint`（見 §7、§8）。

全程沿用現有 LLM 入口 `run_once`（tier / 逾時 / circuit breaker 都繼承）。

---

## 4. 文章當素材：餵「骨架」不餵「全文」

一篇子題文章 3–8 千字，一個領域若有 15 篇，全塞會爆 context、也會讓模型陷在細節裡重述。

**改餵每篇的骨架**，兩種來源擇一（P1 先用便宜的 a）：

- **(a) 現成骨架**：文章的第一段（lead）+ 所有 `## 小標題` 抽出來拼成大綱。零額外成本，純字串處理。
- **(b) 即時濃縮**：對每篇子題文章跑一次便宜的 Haiku 濃縮（tier=low），產出 150–300 字摘要。品質好但多花 token。

餵進去的每篇長這樣：

```
【子題文章 3】《讀書筆記這件事，大多數人做錯了》
大綱：為什麼記不住 / 主動回想 vs 重讀 / 筆記的三層 / ...
（lead 或濃縮摘要 150 字）
```

這樣模型看到的是**各篇的骨架**，綜述自然聚焦在「這些子題合起來講了什麼大故事」，而不是把血肉重貼一遍。

---

## 5. Prompt 設計（`llm_prompts.py` 新增 `COMPILATION_PROMPT`）

要點：
- 定位：「以下是同一領域下幾篇**已寫好的文章**的骨架，請綜合成一篇領域級長文」。
- 任務：點出跨子題的**主線、演進脈絡、彼此張力**；用 `[1][2]` 引用來源子題文章（比照現有注腳規則）。
- 誠實煞車：「若這些文章之間沒有明顯共通脈絡，老實說、不要硬串」（比照 insight prompt）。
- 篇幅：走 `auto_length`，依**子題文章數**縮放（5 篇→中等、15 篇→長），不是依筆記數。
- 沿用去 AI 味鐵律（`ANTI_AI_VOICE_RULES` 注入，比照其他產文章 prompt）。

---

## 6. 避免過期（Staleness）——核心機制

問題：子題文章重生、或領域多了新子題文章，領域綜述就過期了。

**存來源指紋**：領域綜述 draft 的 `meta` 記：

```json
{
  "domain_idx": 7,
  "domain_name": "廣告與文案",
  "source_draft_ids": ["<article-uuid-1>", "<article-uuid-2>", ...],
  "fingerprint": "<hash of sorted [(draft_id, updated_at)]>"
}
```

**過期偵測**（唯讀、便宜）：現在該領域的子題文章集合（id + updated_at）重算 fingerprint，和存的比：
- 有新子題文章、或某篇 `updated_at` 變新、或某篇被刪 → fingerprint 不同 → **判定過期**。

**處理策略（分階段）**：
- **P1 被動（推薦先做）**：只標記 `is_stale`，前端顯示「來源已更新，可重新生成」按鈕，使用者按了才重生。省 token、使用者掌控、實作簡單。
- **P2 主動**：背景 worker 定期掃 stale 的領域綜述，自動重生（有節流）。

**對付 Leiden 重編號漂移**（先前查證的坑）：因為存的是**子題文章的 `draft_id`（真實 draft row）**、不是volatile 的 `domain_idx`，重跑聚類後——
- 舊子題文章 id 還在但可能不再對應新領域 → fingerprint 對不上 → 乾淨地判定過期，走重生。
- 不會因編號漂移就靜默失效。這比子題文章那層（純靠 marker 字面比對）更穩。

---

## 7. 資料模型改動（最小）

`Draft` 目前欄位：`id, cluster_id, title, content, draft_type, status, cluster_ids(JSON), created_at, updated_at`。

**加一個通用 `meta` JSON 欄**（一支 Alembic migration，未來也好擴充）：
- `draft_type` 新值：`"compilation"`。
- `meta` 存 §6 的來源指紋。
- `is_stale` 不落庫，讀時即時算（避免同步問題）；或落庫但由過期偵測維護。

`schemas/draft.py` 的 `DraftOut` / `DraftListItem` 補 `draft_type='compilation'` 與 `is_stale`、`meta` 選填。

---

## 8. 觸發與節流

**何時生**：
- **手動（P1）**：`/drafts` 頁「生成領域綜述」按鈕，或右鍵某領域 → 生成。
- **半自動（P2）**：在 `run_auto_generation` 之後加 **Phase C**——對「子題文章 ≥K 且尚無 compilation 或已 stale」的領域各生一篇。

**節流**：沿用 `draft_generation_concurrency`、`claude_call_timeout_seconds`。領域數量級小（現況 60 領域），一輪跑幾個即可。

---

## 9. 前端

- `drafts/page.tsx` 的類型篩選加「領域綜述」；`typeLabel` / `typeChipClass` 加 `compilation`（配一個新顏色，例如深藍）。
- 領域綜述卡片顯示 `is_stale` 徽章（「來源已更新」）+ 一鍵重生。
- 綜述內文的 `[1][2]` 注腳指向**來源子題文章**（而非筆記），點擊跳到那篇文章。

---

## 10. 分階段落地

| 階段 | 內容 | 產出 |
|---|---|---|
| **P1（MVP）** | 手動觸發單一領域 + 餵骨架(a) + 落庫 + 被動 stale 標記 | 能手動生一篇領域綜述、會顯示過期 |
| **P2** | 半自動 Phase C worker + 前端 chip / stale badge / 一鍵重生 | 文章追平後自動補領域綜述 |
| **P3** | 主動重生 stale + 素材升級為濃縮(b) + 只挑領域最核心幾篇 | 品質與自動化再上一層 |

先做 P1 驗證「合出來的東西好不好看」，好再往上疊。

---

## 11. 風險與取捨

- **垃圾進垃圾出**：綜述品質吃子題文章品質。子題文章爛，合輯也爛。
- **重編號漂移**：staleness 機制吸收，但偶爾會多重生一次（可接受）。
- **Token**：每篇領域綜述 = 一次中大型呼叫（+ 選 b 的話多幾次濃縮）。60 領域 ≈ 60 次，可控。
- **「小文章更新→大文章過期」是常態**，不是 bug。靠 staleness + 使用者掌控處理，不強求即時同步。
- **和「切細巨無霸子題」互補**：本規劃解「往上合」，切細解「往下分」。兩個一起，才是「精緻小菜 + 豐盛合菜」的完整解。

---

## 12. 會動到的檔案（實作時）

- 後端：`services/ai/llm_prompts.py`（新 prompt）、`services/ai/draft_generator.py`（新 `generate_compilation`）、`workers/tasks/domain_synthesis.py`（新，收集/門檻/落庫/過期偵測）、`workers/tasks/leiden_draft.py` 或 `run_auto_generation`（Phase C，P2）、`models/draft.py` + Alembic（`meta` 欄）、`schemas/draft.py`、`api/v1/drafts.py`（端點 + 清單過濾 + 過期查詢）。
- 前端：`app/drafts/page.tsx`（類型 chip / stale badge / 一鍵重生）。
- 文檔：`docs/design.md`（把新階層畫進資料流圖）、`docs/tuning.md`（新門檻 K、Phase C 節流）。
