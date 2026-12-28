#!/usr/bin/env python3
"""icon_lab.py — App icon Agent 的機械檢查工具（《App icon 設計》書 3-3、3-4、3-6、2-7、2-8）

只做量得出來的事：縮小、塗黑、轉灰階、亮度差、剪影重疊、色相距離、貼進主畫面截圖。
「好不好找、好不好懂」不在這裡判斷——那是閘門 2、4 的人做的。

SVG 約定：1024×1024 viewBox，背景元素加 id="bg"（其餘都算主體）。
安裝：pip install resvg-py pillow   （Windows / macOS / Linux 都有預編譯版）

用法：
  python icon_lab.py sheet  a.svg b.svg ... --out sheet.png [--family 家族資料夾]
  python icon_lab.py home   icon.svg --shot 主畫面.png --box x,y,size --out home.png
  python icon_lab.py palette 洋蔥=#E8B530 豆莢=#D94436 ...
  python icon_lab.py export icon.svg --sizes 1024,180,192,512 --outdir out   （不透明、不切圓角）
  python icon_lab.py split  icon.svg --outdir layers   （id="bg" 與 id="layer-*" 各存一檔，給 3-5 分圖層）
"""
import argparse, colorsys, io, json, math, re, sys
from pathlib import Path
import xml.etree.ElementTree as ET
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps, ImageStat

try:
    import resvg_py
except ImportError:
    sys.exit("缺 resvg-py：pip install resvg-py pillow")

ET.register_namespace("", "http://www.w3.org/2000/svg")


def render(svg_text, px):
    data = resvg_py.svg_to_bytes(svg_string=svg_text, width=px, height=px)
    return Image.open(io.BytesIO(bytes(data))).convert("RGBA")


def strip_bg(svg_text):
    root = ET.fromstring(svg_text)
    found = False
    for parent in root.iter():
        for child in list(parent):
            if child.get("id") == "bg":
                parent.remove(child); found = True
    return ET.tostring(root, encoding="unicode"), found


def lum(rgb):  # 相對亮度（WCAG），0–1
    def ch(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = rgb[:3]
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def mean_rgb(img, mask):
    if not mask.histogram()[255]: return (0, 0, 0)
    return tuple(ImageStat.Stat(img.convert("RGB"), mask).mean)


def rounded(img):
    s = img.size[0]
    m = Image.new("L", (s * 4, s * 4), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, s * 4 - 1, s * 4 - 1], radius=int(s * 4 * 0.2237), fill=255)
    m = m.resize((s, s), Image.LANCZOS)
    out = img.copy(); out.putalpha(m); return out


class Icon:
    def __init__(self, path):
        self.path = Path(path); self.name = self.path.stem
        self.svg = self.path.read_text(encoding="utf-8")
        self.color = render(self.svg, 256)
        fg_svg, self.has_bg = strip_bg(self.svg)
        fg = render(fg_svg, 256)
        self.mask = fg.split()[3].point(lambda a: 255 if a > 127 else 0)
        bgmask = ImageOps.invert(self.mask)
        self.fg_rgb = mean_rgb(self.color, self.mask)
        self.bg_rgb = mean_rgb(self.color, bgmask)

    def silhouette(self, px):
        im = Image.new("RGB", (256, 256), "white"); im.paste((0, 0, 0), mask=self.mask)
        return im.resize((px, px), Image.LANCZOS)

    def gray(self, px):
        return ImageOps.grayscale(self.color.convert("RGB")).resize((px, px), Image.LANCZOS)

    def at(self, px):
        return render(self.svg, px)

    def metrics(self):
        lf, lb = lum(self.fg_rgb), lum(self.bg_rgb)
        hi, lo = max(lf, lb), min(lf, lb)
        cover = self.mask.histogram()[255] / (256 * 256)
        bbox = self.mask.getbbox() or (0, 0, 0, 0)
        return {
            "主體平均色": "#%02X%02X%02X" % tuple(int(c) for c in self.fg_rgb),
            "背景平均色": "#%02X%02X%02X" % tuple(int(c) for c in self.bg_rgb),
            "灰階亮度差": round(abs(lf - lb), 3),
            "對比比": round((hi + 0.05) / (lo + 0.05), 2),
            "主體佔畫面": f"{cover:.0%}",
            "主體外框(256格)": bbox,
            "有id=bg": self.has_bg,
        }


def iou(a, b, aligned=False):
    ma, mb = a.mask, b.mask
    if aligned:  # 各自裁到外框再縮成同尺寸：比「形狀」而不比「位置大小」
        ma = ma.crop(ma.getbbox() or (0, 0, 256, 256)).resize((128, 128))
        mb = mb.crop(mb.getbbox() or (0, 0, 256, 256)).resize((128, 128))
    da = ma.resize((64, 64)).point(lambda v: 255 if v > 127 else 0)
    db = mb.resize((64, 64)).point(lambda v: 255 if v > 127 else 0)
    inter = ImageChops.multiply(da, db).histogram()[255]
    uni = ImageChops.lighter(da, db).histogram()[255]
    return round(inter / uni, 2) if uni else 0.0


def font(sz):
    for f in ["msjh.ttc", "C:/Windows/Fonts/msjh.ttc", "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
              "/System/Library/Fonts/PingFang.ttc", "NotoSansCJK-Regular.ttc"]:
        try: return ImageFont.truetype(f, sz)
        except OSError: pass
    return ImageFont.load_default()


def cmd_sheet(args):
    cands = [Icon(p) for p in args.svgs]
    fam = [Icon(p) for p in sorted(Path(args.family).glob("*.svg"))] if args.family else []
    allx = cands + fam
    # 欄：1x 29px（設定清單實際感受）｜1x 60px（主畫面）｜60 塗黑｜60 灰階｜60 模糊｜180 參考
    cols = [("29", lambda i: rounded(i.at(29))), ("60", lambda i: rounded(i.at(60))),
            ("塗黑", lambda i: i.silhouette(60)), ("灰階", lambda i: i.gray(60)),
            ("模糊", lambda i: rounded(i.at(60)).filter(ImageFilter.GaussianBlur(2.5))),
            ("180", lambda i: rounded(i.at(180)))]
    cw, rh, lw = 200, 200, 220
    sheet = Image.new("RGB", (lw + cw * len(cols), 60 + rh * len(allx)), "#F2F2F2")
    d = ImageDraw.Draw(sheet); f = font(22)
    for j, (t, _) in enumerate(cols): d.text((lw + j * cw + 10, 15), t, fill="#333", font=f)
    for i, ic in enumerate(allx):
        y = 60 + i * rh
        tag = "（家族）" if ic in fam else ""
        d.text((10, y + 80), ic.name + tag, fill="#000", font=f)
        for j, (_, fn) in enumerate(cols):
            im = fn(ic); x = lw + j * cw + (cw - im.size[0]) // 2
            sheet.paste(im, (x, y + (rh - im.size[1]) // 2), im if im.mode == "RGBA" else None)
    sheet.save(args.out)
    # 一頁排開（3-3 第 1 層）：全部 29px 排一排 + 塗黑一排，給「一臂遠」看
    strip = Image.new("RGB", (40 + 70 * len(allx), 170), "#FFFFFF")
    for i, ic in enumerate(allx):
        a = rounded(ic.at(29)); strip.paste(a, (20 + 70 * i, 20), a)
        strip.paste(ic.silhouette(29), (20 + 70 * i, 100))
    strip_path = Path(args.out).with_name(Path(args.out).stem + "-一頁排開.png"); strip.save(strip_path)

    report = {"候選": {c.name: c.metrics() for c in cands}, "家族": {c.name: c.metrics() for c in fam},
              "剪影重疊(原位)": {}, "剪影重疊(對齊外框)": {}}
    for a_i, a in enumerate(allx):
        for b in allx[a_i + 1:]:
            if a in fam and b in fam: continue
            k = f"{a.name} × {b.name}"
            report["剪影重疊(原位)"][k] = iou(a, b)
            report["剪影重疊(對齊外框)"][k] = iou(a, b, aligned=True)
    report["說明"] = ("灰階亮度差 <0.25 或 對比比 <3 → 單色模式可能糊成一片（2-7），要人眼確認；"
                    "剪影重疊(對齊外框) ≥0.75 → 塗黑後形狀可能太像（2-2、2-8），要人眼確認。"
                    "門檻是⚪工作值，只用來排優先看哪幾張，不判定好壞。")
    out_json = Path(args.out).with_suffix(".json")
    out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"\n輸出：{args.out}、{strip_path}、{out_json}")


def cmd_home(args):
    shot = Image.open(args.shot).convert("RGB")
    x, y, s = (int(v) for v in args.box.split(","))
    ic = rounded(render(Path(args.svg).read_text(encoding="utf-8"), s))
    out = shot.copy(); out.paste(ic, (x, y), ic)
    out.save(args.out)
    small = out.resize((out.size[0] // 4, out.size[1] // 4), Image.LANCZOS)  # 縮小檢視＝一臂遠
    small_path = Path(args.out).with_name(Path(args.out).stem + "-縮小.png"); small.save(small_path)
    gray = ImageOps.grayscale(out); gray_path = Path(args.out).with_name(Path(args.out).stem + "-灰階.png"); gray.save(gray_path)
    print(f"輸出：{args.out}、{small_path}、{gray_path}")


def cmd_palette(args):
    rows = []
    for item in args.pairs:
        name, hexv = item.split("=")
        h = hexv.lstrip("#"); rgb = tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
        hh, ll, ss = colorsys.rgb_to_hls(*(c / 255 for c in rgb))
        rows.append((name, hexv, round(hh * 360), round(lum(rgb), 3), round(ss, 2)))
    print("名稱\t色值\t色相°\t亮度\t飽和")
    for r in sorted(rows, key=lambda r: r[2]): print("\t".join(map(str, r)))
    print("\n色相最近的組合（色相差° / 亮度差）：")
    pairs = []
    for i, a in enumerate(rows):
        for b in rows[i + 1:]:
            dh = abs(a[2] - b[2]); dh = min(dh, 360 - dh)
            pairs.append((dh, round(abs(a[3] - b[3]), 3), a[0], b[0]))
    for dh, dl, a, b in sorted(pairs)[:5]:
        print(f"  {a} × {b}：{dh}° / {dl}")
    print("\n低飽和（<0.25）的色會在主畫面上沉下去（2-4）：",
          [r[0] for r in rows if r[4] < 0.25] or "無")


def cmd_export(args):
    svg = Path(args.svg).read_text(encoding="utf-8"); od = Path(args.outdir); od.mkdir(parents=True, exist_ok=True)
    for sz in (int(v) for v in args.sizes.split(",")):
        im = render(svg, sz); flat = Image.new("RGB", im.size, "white"); flat.paste(im, mask=im.split()[3])
        if im.split()[3].getextrema()[0] < 255:
            print(f"⚠ {sz}：原圖有透明區，已補白——檢查背景是不是沒鋪滿（3-7）")
        out = od / f"{Path(args.svg).stem}-{sz}.png"; flat.save(out); print("輸出：", out)


def cmd_split(args):
    root = ET.fromstring(Path(args.svg).read_text(encoding="utf-8")); od = Path(args.outdir); od.mkdir(parents=True, exist_ok=True)
    kids = [c for c in root if c.get("id") == "bg" or (c.get("id") or "").startswith("layer")]
    if not kids: sys.exit("找不到 id=\"bg\" 或 id=\"layer-*\" 的頂層元素")
    for k in kids:
        new = ET.Element(root.tag, root.attrib); new.append(k)
        out = od / f"{k.get('id')}.svg"; out.write_text(ET.tostring(new, encoding="unicode"), encoding="utf-8"); print("輸出：", out)


def main():
    p = argparse.ArgumentParser(); sp = p.add_subparsers(dest="cmd", required=True)
    a = sp.add_parser("sheet"); a.add_argument("svgs", nargs="+"); a.add_argument("--out", default="sheet.png"); a.add_argument("--family")
    b = sp.add_parser("home"); b.add_argument("svg"); b.add_argument("--shot", required=True); b.add_argument("--box", required=True); b.add_argument("--out", default="home.png")
    c = sp.add_parser("palette"); c.add_argument("pairs", nargs="+")
    e = sp.add_parser("export"); e.add_argument("svg"); e.add_argument("--sizes", default="1024"); e.add_argument("--outdir", default="out")
    f = sp.add_parser("split"); f.add_argument("svg"); f.add_argument("--outdir", default="layers")
    args = p.parse_args()
    {"sheet": cmd_sheet, "home": cmd_home, "palette": cmd_palette, "export": cmd_export, "split": cmd_split}[args.cmd](args)


if __name__ == "__main__":
    main()
