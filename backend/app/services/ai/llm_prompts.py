"""
LLM 提示詞與純函式（無 anthropic／sqlalchemy），供 benchmark 理論模式與服務模組共用。
若修改內文，請同步所有引用處行為。
"""

# ── Analyzer ───────────────────────────────────────────

ANALYSIS_PROMPT = """\
Analyze the following note content and return a JSON object with exactly these fields:

{
  "is_junk": <true if content is gibberish, raw HTML/CSS, timestamp-only, or has no meaningful information; false otherwise>,
  "junk_reason": "<brief reason if is_junk is true, else null>",
  "title": "<5-12 word title capturing the core idea; null if is_junk>",
  "concept_count": <integer, number of distinct substantive concepts>,
  "abstract_weight": <float 0.0-1.0, how abstract and article-worthy these concepts are>,
  "summary": "<1-2 sentences of GENUINE INSIGHT — synthesize the key idea in your own words, do NOT copy or paraphrase the opening sentences; null if is_junk>",
  "tags": ["<2 to 8 short topical tags, each 2-8 characters preferred, ALL in Traditional Chinese (繁體中文) only; nouns or short phrases; no punctuation; empty array if is_junk>"]
}

Rules:
- is_junk = true when content is: raw HTML/CSS code, timestamps with no text, repeated symbols, encoding errors, less than 10 meaningful words, a single URL with no surrounding explanation, or social media share links with no readable content
- title: concise, no quotes, captures the single most important takeaway. ALWAYS use Traditional Chinese (繁體中文). Example: "辨識文風的關鍵在於大量閱讀", "謠言傳播速度遠超真相的科學證據"
- concept_count: 0 if is_junk
- abstract_weight: 0.0 if is_junk
- summary: Write a genuine 1-2 sentence synthesis that captures WHY this note matters or what insight it contains. Never start with the same words as the note. ALWAYS respond in Traditional Chinese (繁體中文).
- tags: Specific topics/themes for this note (e.g. 行銷、認知心理、產品策略). MUST be Traditional Chinese only. No English. Max 8 tags. Use [] if is_junk.

Note content:
---
{text}
---

Respond with ONLY the JSON object, no markdown, no explanation."""

# ── Connector verify ───────────────────────────────────

VERIFY_PROMPT = """\
你是一個知識連結專家。請分析以下兩則筆記之間是否存在有意義的深層關聯。

筆記 A：
{note_a}

筆記 B：
{note_b}

請找出最有價值的抽象連結——不是表面相似，而是底層的概念共通、因果關係、類比對照、或跨領域啟發。

即使兩則筆記的主題不同，只要它們共享底層概念（例如：認知偏誤 ↔ 投資行為、心理學原理 ↔ UI設計），就算是有意義的連結。

用 JSON 回覆：
{{
  "is_meaningful": true/false,
  "connection_type": "semantic|conceptual|causal|contrasting|analogical",
  "strength": 0.0-1.0 之間的數字,
  "explanation": "用一句繁體中文描述這個連結"
}}

如果連結只是表面的（例如都是中文、都提到某個常見詞），設 is_meaningful=false。"""

# ── Draft ──────────────────────────────────────────────

MAX_NOTES_IN_PROMPT = 72

DRAFT_GENERATION_PROMPT = """\
你是一位專業的繁體中文文章編輯。以下是多篇同主題的筆記原文（每篇有編號），請幫我整理成一篇結構清晰、好讀的文章草稿（Markdown 格式）。

筆記素材：
{notes_text}

要求：
- 用繁體中文撰寫
- 寫一個精準概括主題的標題（# 標題）
- 按邏輯分成 {para_min}-{para_max} 個主要段落或章節，每段用小標題（## 小標題）區隔；素材多時可細分，避免全部擠成少數大段
- 全文字數目標約 {word_min}-{word_max} 字（繁體中文），依素材量充實內容，避免過度濃縮成摘要體
- 盡量保留筆記的原文內容和觀點，不要大幅改寫
- 在不同筆記段落之間，加上 1-2 句過渡句，讓讀者理解前後邏輯關係
- 做基礎潤飾：修正錯字、統一用詞、讓句子更通順，但保留原文風格
- 去除明顯重複的內容，保留最完整的版本
- 不要捏造筆記中沒有的事實或觀點

**注腳標記規則（重要）：**
- 當某段內容主要來自某篇筆記時，在該段落末尾加上 [1]、[2]、[3] 等標記，對應筆記編號
- 一個段落可以引用多篇筆記，例如 [1][3]
- 過渡句和你補充的邏輯不需要標記
- 不要在文末附加任何來源列表（我會自動生成）

請直接輸出完整草稿（從 # 標題 開始）："""


def _truncate_for_draft(text: str, max_chars: int) -> str:
    t = (text or "").strip()
    if len(t) <= max_chars:
        return t
    return t[:max_chars].rstrip() + "…（以下略，已截斷以節省 API）"


def _length_hints(n_notes: int) -> dict[str, int]:
    n = max(1, min(n_notes, MAX_NOTES_IN_PROMPT))
    para_min = max(3, min(6, 2 + n // 25))
    para_max = max(para_min + 1, min(14, 5 + n // 8))
    word_min = 600 + n * 95
    word_max = min(10000, 1000 + n * 280)
    return {"para_min": para_min, "para_max": para_max, "word_min": word_min, "word_max": word_max}
