"""
極簡 RTF → 純文字（無外部相依）。

RTF 是 control-word 格式：以 \\keyword 控制碼、{ } 群組、\\'xx 十六進位轉義組成。
這裡做「取文字、丟控制碼」的保守抽取，足以還原筆記正文；不還原排版/圖片。
處理：\\par/\\line/\\tab → 換行/tab、\\'xx → 對應位元組（按 ansicpg 或 cp1252 解）、
{\\*...} 忽略群組（如 \\fonttbl、\\colortbl、\\pict）整段丟棄。
"""
import re

# 需要整段忽略的破壞性群組（字型表、顏色表、圖片、物件等）
_SKIP_GROUPS = (
    "fonttbl", "colortbl", "stylesheet", "info", "pict", "object",
    "themedata", "colorschememapping", "latentstyles", "datastore", "generator",
)


def extract_rtf_text(content: bytes) -> str:
    # RTF 本體是 ASCII 骨架；先寬鬆解碼取骨架，\\'xx 再逐一還原
    text = content.decode("latin-1", errors="replace")

    # 找出 ansicpg 宣告的 code page（如 \ansicpg950 → cp950）
    cp_match = re.search(r"\\ansicpg(\d+)", text)
    codepage = f"cp{cp_match.group(1)}" if cp_match else "cp1252"

    out: list[str] = []
    i = 0
    n = len(text)
    depth = 0
    skip_depth = None  # 進入需忽略群組時記錄其深度

    while i < n:
        c = text[i]

        if c == "{":
            depth += 1
            # 偵測 {\keyword ...}（單反斜線，如 \fonttbl）與 {\*\keyword ...}（忽略群組）
            m = re.match(r"\{(?:\\\*)?\\([a-zA-Z]+)", text[i:])
            if skip_depth is None and m and m.group(1) in _SKIP_GROUPS:
                skip_depth = depth
            i += 1
            continue

        if c == "}":
            if skip_depth is not None and depth == skip_depth:
                skip_depth = None
            depth -= 1
            i += 1
            continue

        if skip_depth is not None:
            i += 1
            continue

        if c == "\\":
            # 轉義的字面字元 \{ \} \\
            if i + 1 < n and text[i + 1] in "{}\\":
                out.append(text[i + 1])
                i += 2
                continue
            # \'xx 十六進位位元組
            if i + 1 < n and text[i + 1] == "'":
                hexs = text[i + 2:i + 4]
                try:
                    out.append(bytes([int(hexs, 16)]).decode(codepage, errors="replace"))
                except Exception:
                    pass
                i += 4
                continue
            # \uNNNN? Unicode（後面常跟一個備用字元，跳過之）
            um = re.match(r"\\u(-?\d+)\s?", text[i:])
            if um:
                code = int(um.group(1))
                if code < 0:
                    code += 65536
                try:
                    out.append(chr(code))
                except Exception:
                    pass
                i += um.end()
                # 跳過緊接的一個 fallback 字元
                if i < n and text[i] not in "\\{}":
                    i += 1
                continue
            # 一般 control word：\keyword[number]，可有結尾空白
            cw = re.match(r"\\([a-zA-Z]+)(-?\d+)?\s?", text[i:])
            if cw:
                kw = cw.group(1)
                if kw in ("par", "line", "sect"):
                    out.append("\n")
                elif kw == "tab":
                    out.append("\t")
                # 其餘控制碼丟棄
                i += cw.end()
                continue
            # 落單反斜線
            i += 1
            continue

        # 一般字元（忽略裸換行，RTF 換行靠 \par）
        if c not in ("\r", "\n"):
            out.append(c)
        i += 1

    result = "".join(out)
    result = re.sub(r"[ \t]+\n", "\n", result)
    result = re.sub(r"\n{3,}", "\n\n", result)
    return result.strip()
