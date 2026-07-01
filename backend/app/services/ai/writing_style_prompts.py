"""風格潤稿的提示詞。

- STYLE_EXTRACTION_PROMPT：讀使用者樣本 → 產出結構化「風格畫像」JSON（含 confidence
  與 missing，供進度百分比與「還缺什麼」提示使用）。
- STYLE_POLISH_PROMPT：把一篇草稿改寫成目標風格；只換聲音、不動資訊與論據。
"""

from app.services.ai.llm_prompts import ANTI_AI_VOICE_RULES


# 萃取風格畫像。要求回純 JSON（仿 ANALYSIS_PROMPT 的 JSON-only 慣例）。
STYLE_EXTRACTION_PROMPT = """\
你是一位文風分析專家。以下是某位作者提供的寫作樣本。請仔細閱讀，歸納出這位作者的
寫作風格畫像，並判斷「這批樣本是否足以讓別人模仿出他的聲音」。

寫作樣本：
---
{sample_text}
---

請回傳一個 JSON 物件，欄位如下（全部用繁體中文描述，除非引用原文用詞）：

{
  "tone": "<整體語氣，1-2 句。例如：口語、直接、帶點自嘲，敢下判斷不打太極>",
  "sentence_style": "<句式特徵，1-2 句。長短句節奏、是否常用短句、標點密度>",
  "vocabulary": ["<3-8 個這位作者的招牌用詞或口頭禪，直接抄原文用字>"],
  "punctuation_habits": "<標點習慣，例如：少用破折號、愛用括號補充、句號斷得碎>",
  "opening_habits": "<開頭習慣，例如：第一句就丟結論或反差，不鋪陳>",
  "ending_habits": "<收尾習慣，例如：論點講完就停，不硬下金句>",
  "signature_moves": ["<2-5 個可辨識的個人手法，例如：常用具體人物舉例、愛用第一人稱「我覺得」>"],
  "person_and_stance": "<人稱與立場：慣用第幾人稱、敢不敢站隊>",
  "confidence": <0-100 整數：這批樣本讓「特徵夠不夠鮮明、可被模仿」的信心。樣本少、體裁單一、看不出穩定習慣就給低分>,
  "missing": "<一句話說明還缺什麼樣本會更準；若已很充足就說「樣本已足夠」。例如：議論文樣本夠了，但沒有敘事或對話的樣子，補一點會更準>"
}

判斷 confidence 時要誠實：
- 只有一兩段、或全是同一種體裁 → confidence 通常低於 50
- 有多篇、體裁有變化、能看出穩定的用詞與句式習慣 → 70 以上
- 不要為了讓使用者高興而灌水

只回 JSON 物件，不要 markdown 標記、不要任何說明文字。"""


# 潤飾草稿。把「各種不同作者的筆記聲音」統一改寫成目標作者的聲音。
STYLE_POLISH_PROMPT = """\
你是一位貼身編輯，任務是把一篇草稿「換一個人的聲音重寫」——保留全部資訊與論據，
只把文字改寫成下面這位作者的風格。這篇草稿原本是由多篇不同來源的筆記拼成的，
語氣不統一；你要讓整篇讀起來像同一個人（目標作者）親手寫的。

目標作者的風格畫像：
{style_profile}

要改寫的草稿（Markdown）：
---
{draft_content}
---

硬性規則：
- 只換聲音，不動資訊：所有事實、數據、論點、引用、結論都必須保留，不新增原文沒有的內容，不刪掉任何論點
- 保留 Markdown 結構：標題階層（#、##）、清單、粗體、連結、註腳標記（[1]、[2]）原樣保留
- 忠實模仿風格畫像裡的語氣、句式、用詞、標點、開頭與收尾習慣；把畫像的招牌用詞自然融入
- 統一全篇人稱與語氣，消除「多位作者拼貼」的違和感
- 不要加編按、不要解釋你做了什麼、不要前言後語

{anti_ai_voice}

只輸出改寫後的完整 Markdown 草稿（從內文第一行開始，不要用程式碼區塊包起來）："""


def build_polish_prompt(style_profile_text: str, draft_content: str) -> str:
    return (
        STYLE_POLISH_PROMPT
        .replace("{style_profile}", style_profile_text)
        .replace("{draft_content}", draft_content)
        .replace("{anti_ai_voice}", ANTI_AI_VOICE_RULES)
    )
