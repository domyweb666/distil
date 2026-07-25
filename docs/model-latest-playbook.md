# 讓專案自動跟上最新模型

寫給任何會呼叫 Claude / Codex 的專案。前提是你的 code 裡有寫死的模型 ID，例如 `claude-sonnet-4-6`、`gpt-5.6-terra`，然後某天出了 Opus 5，你才發現整套系統還停在半年前的型號。

實作與驗證日期 2026-07-26，環境是 Claude Code CLI 2.1.219 + Codex CLI。

## 先分清楚你走的是哪條管道

三條路能做到的程度差很多，別用同一套解法。

| 取用管道 | 有沒有辦法查到最新型號 | 做法 |
| --- | --- | --- |
| Claude Code CLI（訂閱） | 不能查，但也不用查 | 模型參數填別名 `haiku` / `sonnet` / `opus`，CLI 自己解析成該系列最新版 |
| Anthropic Messages API / OpenAI 相容端點 | 可以，`GET /v1/models`（或 `/models`） | 打端點拿現行清單，挑各系列最新的 |
| Codex CLI | 不能查，沒有列模型的指令 | 不要傳 `-m`，讓 codex 用它自己的預設 |

## Claude Code CLI：用別名

`claude --model` 的說明原文：

> Provide an alias for the latest model (e.g. 'sonnet' or 'opus') or a model's full name (e.g. 'claude-sonnet-4-6').

別名由 CLI 解析成該系列當下的最新版。把 `claude-sonnet-4-6` 換成 `sonnet`，之後出 Sonnet 6 不用回來改 code。訂閱模式吃的是額度池、不是 token 計費，所以自動升版不會有帳單意外。

如果你用的是 `claude-agent-sdk`，`ClaudeAgentOptions(model=...)` 的值會原封不動傳給 CLI，一樣吃別名，不必為此改別的地方。

別名只在 CLI 有效。同一個字串送進 Messages API 會 404。

## API 模式：`/v1/models` 是唯一真的能發現新模型的地方

Anthropic 的 `client.models.list()` 回傳現行模型清單，帶 `id`、`display_name`、`created_at`、`max_input_tokens`、`capabilities`，而且已經依建立時間新→舊排序。OpenAI 相容端點（DeepSeek、OpenRouter、Groq、本機 Ollama）走 `/models`，但不保證排序，有 `created` 就自己排一次。

挑選邏輯可以很笨，因為清單已排序：第一個字串含 `haiku` / `sonnet` / `opus` 的，就是該系列最新版。

```python
def suggest_tiers(models: list[str]) -> dict[str, str]:
    out = {}
    for tier, keyword in (("low", "haiku"), ("mid", "sonnet"), ("high", "opus")):
        hit = next((m for m in models if keyword in m.lower()), "")
        if hit:
            out[tier] = hit
    return out
```

碰到 DeepSeek 這種端點，關鍵字一個都不會命中，回空 dict 就好。列清單讓使用者自己選，不要猜。

API 模式的預設值繼續釘完整 ID，不能改成別名。

## Codex CLI：不指定就是最好的指定

`codex --help` 底下只有 exec / login / mcp / doctor 這些子指令，沒有任何列模型的功能。寫死型號只會愈放愈舊。

比較好的做法是預設留空、組 argv 時不傳 `-m`，由 codex 用它自己的預設模型，跟著 codex 版本走。

代價要講清楚：原本用 low / mid / high 三個型號做的成本分級會全部落在同一個模型上，只剩 reasoning effort 還能分。需要分級就明確填三個型號，填了就照填的走。

## 預設值依模式分流

同一個設定 key 在不同模式要給不同預設，包一層就好：

```python
def _model_default(cli_alias: str, api_model: str) -> str:
    """CLI 訂閱模式給別名（自動跟最新版），API 模式給完整 ID（別名會 404）。
    使用者填過的值一律優先，這裡只管沒填的情況。"""
    mode = get_setting("ai_mode", "cli")
    return cli_alias if mode == "cli" else api_model


@property
def analyzer_model(self) -> str:
    default = _model_default("haiku", "claude-haiku-4-5-20251001")
    return normalize_legacy_model(get_setting("analyzer_model", default), default)
```

## 三個踩過的坑

### 一、設定 UI 會把預設值凍進設定檔

這個最陰。設定頁載入時把後端算出的預設值填進輸入框，使用者按一次儲存，那些值就被寫回設定檔，變成「使用者指定值」。從此你改 code 裡的預設，對這台機器完全沒作用，而且畫面上看起來一切正常。

這次改完在實機的 `config.json` 撈到五個這樣的殘留，全是幾個月前某次按儲存留下來的。手動刪掉才回到新預設。

改預設卻沒生效時，第一步是去看設定檔裡有沒有那個 key，不要先懷疑 code。

想根治的話，儲存時只寫「使用者實際改動過的欄位」，沒動過的別回寫。

### 二、舊 ID 的正規化層要留著，但 fallback 要跟著模式走

多數專案都有一層「舊 config 寫著已下架的 ID，自動改寫成現行預設」的邏輯。改成別名之後這層還是要留，舊使用者的設定檔裡仍然躺著 `claude-3-5-haiku-20241022` 這種東西。

要改的只有 fallback 值：CLI 模式改寫成別名，API 模式改寫成完整 ID。

### 三、有沒有別的地方在用模型字串做判斷

我們的 Codex 轉接層用字串比對決定工作量級：

```python
if "haiku" in source_model: return "low"
if "sonnet" in source_model: return "mid"
if "opus" in source_model: return "high"
```

別名剛好仍然含這些關鍵字，所以沒壞。換成別的命名就會靜默失效。改模型字串之前先全域搜一次，看有誰在對它做 `in` / `startswith` / 正則。

## 驗收

不要靠推測，這幾項都能實打：

- CLI 支援什麼，讀 `--help` 原文，不要憑印象
- API 清單直接 curl 一次，看真實回傳，不要相信文件裡的範例
- 補測試矩陣：每種模式 × 每個模型 key，確認拿到的是別名還是完整 ID；確認使用者填過的值蓋得過預設；確認舊 ID 仍被正規化
- 改完打一次真實端點，確認執行中的服務吃到新預設（有設定檔快取的話這步會抓到你忘了重啟）

## 可以直接照抄的檢查清單

- [ ] 全域搜寫死的模型 ID，列出所有出現的地方
- [ ] 分清楚每個地方走的是 CLI 還是 API
- [ ] CLI 那些改成別名
- [ ] API 那些維持完整 ID，另外做一支 `/v1/models` 偵測
- [ ] Codex 那些改成不傳 `-m`，並想清楚 tier 分級要不要保留
- [ ] 檢查有沒有程式在對模型字串做關鍵字判斷
- [ ] 檢查設定檔有沒有凍結的舊預設，清掉
- [ ] 補測試，每種模式的每個 key 都要有
- [ ] 對執行中的服務打一次，確認新預設真的生效
