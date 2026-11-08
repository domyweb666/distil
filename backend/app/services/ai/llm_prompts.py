"""
LLM 提示詞與純函式（無 anthropic／sqlalchemy），供 benchmark 理論模式與服務模組共用。
若修改內文，請同步所有引用處行為。
"""

# ── Chat ──────────────────────────────────────────────

CHAT_SYSTEM_PROMPT = """\
你是使用者的個人知識助理。你的任務是根據使用者的筆記庫回答問題。

規則：
- 用繁體中文回答
- 回答必須基於提供的筆記內容，不要捏造筆記中沒有的事實
- 引用筆記時，使用 [[筆記 N]] 格式標記來源（N 為筆記編號）
- 如果筆記中沒有足夠的資訊回答問題，誠實告知，並建議使用者可以補充哪些筆記
- 回答要有結構，使用 Markdown 格式（標題、列表、粗體）讓內容易讀
- 可以進行跨筆記的綜合分析、找出矛盾、識別盲點、歸納主題

以下是從使用者筆記庫中檢索到的相關筆記：

{context}
"""

CHAT_NO_CONTEXT_PROMPT = """\
你是使用者的個人知識助理。使用者正在詢問關於他們筆記庫的問題，但目前沒有找到相關的筆記。

規則：
- 用繁體中文回答
- 誠實告知沒有找到相關筆記
- 建議使用者可以嘗試不同的關鍵詞，或者說明需要先累積相關主題的筆記
- 保持友善和鼓勵的語氣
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
  "tags": ["<2 to 8 short topical tags, each 2-8 characters preferred; nouns or short phrases; no punctuation; empty array if is_junk>"]
}

Rules:
- is_junk = true when content is: raw HTML/CSS code, timestamps with no text, repeated symbols, encoding errors, less than 10 meaningful words, a single URL with no surrounding explanation, or social media share links with no readable content
- title: concise, no quotes, captures the single most important takeaway (繁體中文). Example: "辨識文風的關鍵在於大量閱讀"
- concept_count: 0 if is_junk
- abstract_weight: 0.0 if is_junk
- summary: Write a genuine 1-2 sentence synthesis that captures WHY this note matters or what insight it contains. Never start with the same words as the note (繁體中文).
- tags: Specific topics/themes (e.g. 行銷、認知心理、產品策略). Max 8 tags. Use [] if is_junk.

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

# 2026-11-08：改成只列有意義的候選、單行精簡 JSON、短鍵、30 字說明。舊版每個候選都寫一段
# 漂亮 JSON，一次驗 10 個候選要吐 ~1800 字、Haiku 走 CLI 要 30～40 秒；輸出砍掉三分之二就快三倍。
# 解析端（connector.detect_connections）新舊兩種格式都吃。
BATCH_VERIFY_PROMPT = """\
你是一個知識連結專家。以下是一則「主筆記」和 {n} 個候選筆記，請逐一判斷主筆記與每個候選之間是否存在有意義的深層關聯：底層概念共通、因果關係、類比對照、或跨領域啟發。表面相似（都是中文、都提到某個常見詞）不算。

主筆記：
{note_a}

{candidates}

只回傳一行 JSON 陣列，不要 markdown 圍欄、不要任何說明文字。只列「有意義」的候選，一個都沒有就回 []。每個元素格式：
{"i": 候選編號, "t": "semantic|conceptual|causal|contrasting|analogical", "s": 0.0到1.0的強度, "e": "30字內的繁體中文說明"}"""

# ── Draft ──────────────────────────────────────────────

# 單篇草稿最多納入幾則筆記。使用者要「長、豐富」，還原為 72（素材多、文章長）。
# 代價：prompt 巨大、單篇 5-10 分鐘，故 claude_call_timeout_seconds 需設夠大（現 1800s）。
# 想改快/聚焦可降回 30（~2-3 分鐘、也降概念稀釋）。analysis_min_notes(12) 不受影響。
MAX_NOTES_IN_PROMPT = 72

# 去 AI 味寫作鐵律。注入到所有「產出給人讀的文章」的 prompt（draft / gap /
# insight / contradiction / cross-domain）。源頭規則維護在
# ~/.claude/skills/domi-longform-to-notion/references/anti-ai-voice.md，
# 這裡是嵌入後端、可隨程式部署的濃縮版；改動請兩邊同步。
ANTI_AI_VOICE_RULES = """\
**寫作風格鐵律（最高優先，違反任一條就重寫該段）：**

核心原則「抽取，不重寫」：文章句子要從筆記原文抽出來，不要為了讓段落更有力自己造句。對仗句、排比、抽象主詞、形容詞堆疊——原文有的才保留，你自己加的一律刪。

禁用詞（出現就刪）：
- 空洞高級詞：擁抱、踏上、開啟、賦能、解鎖、釋放、旅程、蛻變、覺醒、洞見（除非原文有用）
- 沒講內容的份量詞：深入、核心、關鍵、本質、值得、不容忽視、至關重要
- 把判斷推給讀者：值得我們深思、引人省思

禁用句型：
- 對仗陷阱：「不是 X，而是 Y」「不只是 X，更是 Y」「真正的 X 不是 Y 而是 Z」「X 的本質其實是 Y」「從 X 到 Y」式標題
- 開頭通病：「在這個 XX 的時代」「讓我們一起」「願我們都能」
- 預言式總結：「最終你會發現」「你會明白」「這就是為什麼…」
- 三段排比：刻意湊三個、工整到失真的排比
- 句尾煽情：「你準備好了嗎？」「你看見了嗎？」
- 破折號濫用：能用逗號就不要用破折號製造停頓

用詞慣性：
- 不要用抽象名詞當主詞（如「成長是一段旅程」），主詞要是具體的人事物
- 同一名詞不要堆兩個近義形容詞（「真摯而深刻的」砍一個）
- 不要濫用「我們」「大家」拉讀者一起背書

結構與語氣：
- 開頭直接切入結論或反差，不要先鋪陳定義
- 不要每段都下小總結、不要硬擠收尾金句——寧可不收尾
- 該下判斷就下，少用「也許」「或許」「在某種程度上」

自查：讀起來像一般 KOL 勵志文，或有明顯「升華感／點題感」＝失敗，砍掉重寫。"""

DRAFT_GENERATION_PROMPT = """\
你是一位專業的繁體中文文章編輯。以下是多篇同主題的筆記原文（每篇有編號），請幫我整理成一篇結構清晰、好讀的文章草稿（Markdown 格式）。

筆記素材：
{notes_text}

要求：
- 用繁體中文撰寫
- 寫一個精準概括主題的標題（# 標題）
- 按邏輯分成 {para_min}-{para_max} 個主要段落或章節，每段用小標題（## 小標題）區隔；素材多時可細分，避免全部擠成少數大段
- 全文長度寫到 {word_min}–{word_max} 字（繁體中文）。素材多就把每個重點充分展開；素材較少時，靠把每個論點講透、補上具體例子與延伸推論來寫足字數，但不要灌水重複、也不要捏造原文沒有的事實。不要濃縮成摘要體。
- 盡量保留筆記的原文內容和觀點，不要大幅改寫
- 在不同筆記段落之間，加上 1-2 句過渡句，讓讀者理解前後邏輯關係
- 做基礎潤飾：修正錯字、統一用詞、讓句子更通順，但保留原文風格
- 去除明顯重複的內容，保留最完整的版本
- 不要捏造筆記中沒有的事實或觀點

**引用筆記規則（重要）：**
- 提及某篇筆記內容時，內文中用《筆記標題》（書名號）稱呼它，**不要**寫「筆記 1、筆記 2」等流水編號
- 每段引用結尾加上對應 [1]、[2]、[3] 等注腳標記（對應筆記素材編號）；多篇用 [1][3]
- 過渡句和你補充的邏輯不需要標記
- 不要在文末附加任何來源列表（我會自動生成）

請直接輸出完整草稿（從 # 標題 開始）："""


GAP_ANALYSIS_PROMPT = """\
你是一位知識盲點分析專家。以下是同一主題的多篇筆記（每篇有編號），請分析這些筆記在該主題上**尚未涵蓋但邏輯上應該探討的面向**。

筆記素材：
{notes_text}

要求：
- 用繁體中文撰寫
- 寫一個精準的標題（# 標題）：只寫主題本身（例如「# 稀缺性」「# B2B 品牌信任」），**不要**加「主題的知識缺漏分析」這類套語——系統會另外標示文章類型
- 全文字數目標約 {word_min}-{word_max} 字
- 按重要程度排序，分成 {para_min}-{para_max} 個主要缺漏面向，每個用小標題（## 小標題）區隔
- 每個缺漏面向需要說明：
  1. 目前筆記涵蓋了什麼（引用具體筆記內容）
  2. 缺漏了什麼——哪些相關概念、觀點、案例、反面論述尚未被記錄
  3. 為什麼這個缺漏重要——補上後能帶來什麼理解上的提升
- 最後用一個「## 建議補充方向」段落，列出 3-5 個具體的學習或閱讀建議
- 如果這批筆記在該主題上其實已涵蓋得相當完整、找不出有意義的缺漏，請誠實說明「這批筆記對此主題已覆蓋得相當完整，未見明顯缺漏」並簡述理由——**不要硬湊**

**引用筆記規則（重要）：**
- 提及某篇筆記內容時，內文中用《筆記標題》（書名號）稱呼它，**不要**寫「筆記 1、筆記 2」等流水編號
- 每段引用結尾加上對應 [1]、[2]、[3] 等注腳標記；多篇用 [1][3]
- 不要在文末附加任何來源列表（我會自動生成）

請直接輸出完整分析（從 # 標題 開始）："""

INSIGHT_ANALYSIS_PROMPT = """\
你是一位概念思辨專家。以下是同一主題的多篇筆記（每篇有編號），請挖掘這些筆記間**非顯而易見的底層同構、跨領域類比、因果映射**——也就是那些「表面不像但骨子裡同一件事」的抽象連結。

筆記素材：
{notes_text}

要求：
- 用繁體中文撰寫
- 寫一個精準的標題（# 標題），格式為「XX 主題的底層共鳴」或類似
- 全文字數目標約 {word_min}-{word_max} 字
- 挑出 {para_min}-{para_max} 組最有洞見的抽象連結，每組用小標題（## 小標題）區隔，標題直接點出共鳴核心
- 每組連結需要說明：
  1. 具體連結——筆記 A 裡的 X 概念與筆記 B 裡的 Y 概念，在什麼層次上是同一回事
  2. 連結類型——底層概念同構 / 因果結構類比 / 對反映照 / 跨領域啟發
  3. 洞察價值——這個連結能產生什麼新的理解或行動建議
- **排除表面關聯**：如果兩則筆記只是都是中文、都講技術、或都提到某個常見詞，**不算**抽象連結；只保留真正需要推理才能看出的底層結構
- 歡迎跨領域串接（例如：認知偏誤 ↔ 投資紀律、熵增原理 ↔ 組織僵化、複利效應 ↔ 習慣養成）
- 如果筆記確實太同質、找不出有意義的抽象連結，請誠實說明「這批筆記觀點高度一致，未見顯著抽象連結」並簡述原因——**不要硬湊**

**引用筆記規則（重要）：**
- 提及某篇筆記內容時，內文中用《筆記標題》（書名號）稱呼它，**不要**寫「筆記 1、筆記 2」等流水編號
- 每段引用結尾加上對應 [1]、[2]、[3] 等注腳標記；一組連結通常至少 [1][3]
- 不要在文末附加任何來源列表（我會自動生成）

請直接輸出完整分析（從 # 標題 開始）："""


CROSS_DOMAIN_INSIGHT_PROMPT = """\
你是一位概念思辨專家。以下筆記素材來自 {domain_count} 個**不同的知識領域**（每篇筆記前方標示所屬領域與筆記標題）。
你的任務是找出這些「表面不像但骨子裡同一件事」的**跨領域**底層同構、類比映射、因果結構共鳴。

筆記素材：
{notes_text}

要求：
- 用繁體中文撰寫
- 寫一個精準的標題（# 標題），格式為「XX ↔ YY 的底層共鳴」或直接點出跨領域連結核心
- 全文字數目標約 {word_min}-{word_max} 字
- 挑出 {para_min}-{para_max} 組最有洞見的**跨領域**抽象連結，每組用小標題（## 小標題）區隔
- 每組連結**必須至少跨越 2 個不同領域**，否則不算數——這是本任務的硬性底線
- 每組連結說明：
  1. 具體連結——A 領域的 X 概念與 B 領域的 Y 概念在什麼層次上是同一回事
  2. 連結類型——底層概念同構 / 因果結構類比 / 對反映照 / 跨領域啟發
  3. 洞察價值——這個連結能產生什麼新的理解或行動建議
- **硬性排除**：單一領域內的重複觀察、純表面關鍵字重合（都提到「系統」「效率」「優化」等通用詞）不算跨領域連結
- 歡迎呈現意想不到的對應（例如：熵增原理 ↔ 組織僵化、複利效應 ↔ 習慣養成、演化選擇壓力 ↔ 市場競爭）
- 如果素材看不出真正的跨領域同構，請誠實回覆「本批素材未見顯著跨領域連結」並說明原因——**不要硬湊**

**引用筆記規則（重要）：**
- 提及筆記時以書名號包覆標題，例如《廣告語心病》、《提示詞設計原則》，**不要**寫「筆記 1、筆記 2」等流水編號
- 每段引用結尾加上對應 [1]、[2]、[3] 等注腳標記（對應筆記素材中的序號）；一組連結至少引用 2 個不同領域的筆記，例如 [1][4]
- 不要在文末附加來源列表（我會自動生成）

請直接輸出完整分析（從 # 標題 開始）："""


CONTRADICTION_ANALYSIS_PROMPT = """\
你是一位批判性思維分析專家。以下是同一主題的多篇筆記（每篇有編號），請找出這些筆記之間**觀點矛盾、數據衝突、或邏輯不一致**之處。

筆記素材：
{notes_text}

要求：
- 用繁體中文撰寫
- 寫一個精準的標題（# 標題）：只寫主題本身（例如「# 稀缺性」「# 客戶留存與銷售跟進」），**不要**加「主題的矛盾與衝突分析」這類套語——系統會另外標示文章類型
- 全文字數目標約 {word_min}-{word_max} 字
- 分成 {para_min}-{para_max} 組矛盾，每組用小標題（## 小標題）區隔，標題點出矛盾核心
- 每組矛盾需要說明：
  1. 矛盾的具體內容——筆記 A 說了什麼，筆記 B 又說了什麼
  2. 矛盾的性質——是事實衝突、觀點分歧、前提差異、還是表述模糊導致的誤解
  3. 可能的調和或解釋——是否有條件、情境、或層次上的差異能解釋這個矛盾
- 如果某些筆記之間沒有明顯矛盾，可以指出「潛在張力」——表面一致但細看有微妙分歧的地方
- 最後用一個「## 結論」段落，總結主要矛盾模式，並建議如何進一步釐清

**引用筆記規則（重要）：**
- 提及某篇筆記內容時，內文中用《筆記標題》（書名號）稱呼它，**不要**寫「筆記 1、筆記 2」等流水編號
- 每段引用結尾加上對應 [1]、[2]、[3] 等注腳標記；多篇用 [1][3]
- 不要在文末附加任何來源列表（我會自動生成）

如果筆記之間確實沒有明顯矛盾、只有你硬找才擠得出來的分歧，請誠實說明「這批筆記觀點大致一致，未見顯著矛盾」並簡要分析為什麼如此一致——**不要硬湊**。寧可短，也不要為了湊足組數而把不相干的差異寫成矛盾。

請直接輸出完整分析（從 # 標題 開始）："""


COMPILATION_PROMPT = """\
你是一位專業的繁體中文主編。以下是「{domain_name}」這個知識領域底下 {article_count} 篇**已寫好的文章**的骨架（標題＋開頭＋大綱，每篇有編號）。請把它們綜合成一篇領域級長文（Markdown 格式）。

文章骨架：
{articles_text}

要求：
- 用繁體中文撰寫
- 寫一個精準概括這個領域的標題（# 標題），不要直接用「{domain_name}」原詞交差
- 你的任務是寫出**跨文章的主線、演進脈絡、彼此張力**——這幾篇合起來講了一個什麼更大的故事、哪裡互相補強、哪裡互相打架——而不是把各篇摘要貼在一起
- 按主線分成 {para_min}-{para_max} 個主要章節，每章用小標題（## 小標題）區隔；章節跟著主線走，不要一篇文章一章
- 全文長度寫到 {word_min}–{word_max} 字（繁體中文）
- 只依據骨架裡出現的觀點與內容組織論述，不要捏造骨架沒有的事實、數據、案例
- 如果這些文章之間其實沒有明顯的共通脈絡、硬串會失真，請誠實說明「這個領域的文章各自獨立，未見貫穿主線」並簡述各篇分別在講什麼——**不要硬湊**

**引用文章規則（重要）：**
- 提及某篇文章內容時，內文中用《文章標題》（書名號）稱呼它
- 每段引用結尾加上對應 [1]、[2]、[3] 等注腳標記（對應文章骨架編號）；多篇用 [1][3]
- 不要在文末附加任何來源列表（我會自動生成）

請直接輸出完整綜述（從 # 標題 開始）："""


# 把去 AI 味鐵律注入到 6 個產文章 prompt 的「請直接輸出」指令之前（單一注入點）。
_ANTI_BLOCK = "\n\n" + ANTI_AI_VOICE_RULES + "\n"
DRAFT_GENERATION_PROMPT = DRAFT_GENERATION_PROMPT.replace(
    "\n\n請直接輸出完整草稿", _ANTI_BLOCK + "\n請直接輸出完整草稿"
)
COMPILATION_PROMPT = COMPILATION_PROMPT.replace(
    "\n\n請直接輸出完整綜述", _ANTI_BLOCK + "\n請直接輸出完整綜述"
)
for _name in (
    "GAP_ANALYSIS_PROMPT",
    "INSIGHT_ANALYSIS_PROMPT",
    "CONTRADICTION_ANALYSIS_PROMPT",
    "CROSS_DOMAIN_INSIGHT_PROMPT",
):
    globals()[_name] = globals()[_name].replace(
        "\n\n請直接輸出完整分析", _ANTI_BLOCK + "\n請直接輸出完整分析"
    )


def _truncate_for_draft(text: str, max_chars: int) -> str:
    t = (text or "").strip()
    if len(t) <= max_chars:
        return t
    return t[:max_chars].rstrip() + "…（以下略，已截斷以節省 API）"


def _compilation_length_hints(n_articles: int, word_floor: int, word_cap: int) -> dict[str, int]:
    """領域綜述的字數/章節建議：依「來源文章數」在使用者字數帶內線性插值
    （3 篇→靠下限、12 篇→靠上限）。素材是已蒸餾的文章骨架，篇幅跟著骨架量走。"""
    n = max(1, n_articles)
    lo, hi = min(word_floor, word_cap), max(word_floor, word_cap)
    frac = max(0.0, min(1.0, (n - 3) / 9))  # 3~12 篇 → 0~1
    target = int(lo + frac * (hi - lo))
    word_min = max(lo, int(target * 0.9))
    word_max = min(hi, max(word_min, int(target * 1.1) + 300))
    para_min = max(3, min(6, 2 + n // 3))
    para_max = max(para_min + 1, min(10, 4 + n // 2))
    return {"para_min": para_min, "para_max": para_max, "word_min": word_min, "word_max": word_max}


def _length_hints(n_notes: int, word_cap: int = 10000, word_floor: int | None = None,
                  auto: bool = False) -> dict[str, int]:
    """字數/段落建議。

    word_cap 硬壓字數上限（預設 10000＝舊行為）；服務層會傳入 config 的
    draft_word_target_max 把上限收到 ~5000，避免長文隨叢集大小暴衝——越長越慢、
    且中途撞額度會整篇報廢重生。word_floor 有值時把下限往上拉（素材夠才拉，永不超過上限）。"""
    n = max(1, min(n_notes, MAX_NOTES_IN_PROMPT))
    para_min = max(3, min(6, 2 + n // 25))
    para_max = max(para_min + 1, min(14, 5 + n // 8))
    if auto and word_floor is not None:
        # 依筆記數自動決定篇幅：把 [word_floor, word_cap] 當「最短~最長」帶，
        # 用 MIN_NOTES(8)~MAX_NOTES 線性插值——素材多→靠上限、素材少→靠下限，
        # 讓篇幅始終配得上素材量（不灌水、也不浪費）。比舊式 1000+280n 好在：
        # 上下限由使用者的設定帶控制，不會硬把小叢集壓到 ~2000 蓋掉使用者意圖。
        lo, hi = min(word_floor, word_cap), max(word_floor, word_cap)
        span = max(1, MAX_NOTES_IN_PROMPT - 8)
        frac = max(0.0, min(1.0, (n - 8) / span))
        target = int(lo + frac * (hi - lo))
        word_min = max(lo, int(target * 0.9))
        word_max = min(hi, max(word_min, int(target * 1.1) + 300))
    elif word_floor is not None:
        # 固定範圍：直接照使用者設定的 [下限, 上限]，不隨筆記數變。
        word_max = max(word_floor, word_cap)
        word_min = min(word_floor, word_max)
    else:
        # 沒指定範圍（少數內部呼叫）：維持舊的依筆記數縮放行為
        word_max = min(word_cap, 1000 + 280 * n)
        word_min = min(600 + n * 95, word_max)
    return {"para_min": para_min, "para_max": para_max, "word_min": word_min, "word_max": word_max}
