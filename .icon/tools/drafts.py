"""筍記 icon 草稿產生器：每張 = 背景 + 平塗主體。跑法：python -X utf8 .icon/tools/drafts.py"""
from pathlib import Path
OUT=Path(__file__).resolve().parents[1]/"02-草稿"
G="#2F6B1F"; C="#FFF3D6"; Y="#F6C65B"; O="#DE9A35"; L="#B7DC6A"
BODY="M512 130 C590 290 752 500 752 706 Q752 884 590 884 L434 884 Q272 884 272 706 C272 500 434 290 512 130Z"
def p(d,f,x=""): return f'<path d="{d}" fill="{f}" {x}/>'
def ln(d,c,w): return f'<path d="{d}" fill="none" stroke="{c}" stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round"/>'
def grp(s,t): return f'<g transform="{t}">{s}</g>'
def clip(s,d=BODY,i="k"): return f'<clipPath id="{i}"><path d="{d}"/></clipPath><g clip-path="url(#{i})">{s}</g>'
def save(n,s,bg=G):
    (OUT/f"{n}.svg").write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024"><rect id="bg" width="1024" height="1024" fill="{bg}"/><g id="layer-main">{s}</g></svg>',encoding="utf-8")
# 左右筍殼：從外側底部包上來，尖端微外翻
HL="M232 600 C300 640 440 730 512 884 L430 884 Q250 884 232 700Z"
HR="M792 600 C724 640 584 730 512 884 L594 884 Q774 884 792 700Z"
nib=ln("M512 330 L512 540",G,30)+f'<circle cx="512" cy="566" r="48" fill="{G}"/>'
save("A1-筆尖筍",p(BODY,C)+nib+p(HL,Y)+p(HR,O))
save("A2-筆尖筍斜",grp(p(BODY,C)+nib+p(HL,Y)+p(HR,O),"rotate(24 512 512)"))
save("A3-筆尖筍單殼",p(BODY,C)+nib+clip(p("M200 610 C420 640 640 740 800 900 L200 960Z",Y)))
# B 翻開的書長出筍
sh="M512 110 C566 220 660 380 660 530 Q660 690 512 720 Q364 690 364 530 C364 380 458 220 512 110Z"
bL="M500 900 C420 800 280 770 130 790 L130 560 C290 545 430 590 500 700Z"; bR="M524 900 C604 800 744 770 894 790 L894 560 C734 545 594 590 524 700Z"
save("B1-書長筍",p(sh,Y)+clip(p("M340 420 C480 440 600 520 680 640 L680 800 L340 800Z",O),sh)+p(bL,C)+p(bR,C))
save("B2-書頁成筍",p("M512 120 C590 260 660 420 660 560 C600 620 540 740 512 880 C484 740 424 620 364 560 C364 420 434 260 512 120Z",Y)+p("M490 890 C470 730 330 590 130 560 L130 760 C290 760 420 800 490 890Z",C)+p("M534 890 C554 730 694 590 894 560 L894 760 C734 760 604 800 534 890Z",C))
save("B3-三頁合攏",p("M512 130 C620 300 650 640 512 884 C374 640 404 300 512 130Z",Y)+p("M250 330 C400 450 480 640 490 884 C320 860 210 640 250 330Z",C)+p("M774 330 C624 450 544 640 534 884 C704 860 814 640 774 330Z",C))
# C 橫切面：一節一節的筍腔 = 筆記的一行行
IN="M512 250 C572 380 676 540 676 700 Q676 812 580 812 L444 812 Q348 812 348 700 C348 540 452 380 512 250Z"
rows=[(400,34),(490,72),(580,104),(670,126),(752,112)]
rw=lambda c,w=34:"".join(ln(f"M{512-h} {y} L{512+h} {y}",c,w) for y,h in rows)
save("C1-切面",p(BODY,Y)+p(IN,C)+rw(O))
save("C2-切面斜",grp(p(BODY,Y)+p(IN,C)+rw(O),"rotate(18 512 512)"))
r3="".join(ln(f"M{512-h} {y} L{512+h} {y}",G,46) for y,h in[(470,44),(600,100),(730,132)])
save("C3-三行",p(BODY,C)+r3)
save("C4-三行短尾",p(BODY,C)+ln("M456 470 L568 470",G,46)+ln("M400 600 L624 600",G,46)+ln("M380 730 L530 730",G,46))
# D 極簡筍殼
save("D1-斜包三層",clip(p(BODY,L)+p("M200 1000 L200 540 C360 480 480 400 620 300 L900 300 L900 1000Z",G)+p("M200 1000 L200 575 C380 515 510 430 640 330 L900 330 L900 1000Z",C)+p("M100 1000 L100 560 C420 600 620 680 800 800 L800 1000Z",G)+p("M100 1000 L100 600 C400 640 600 720 760 850 L760 1000Z",Y)))
T="M512 130 C580 270 640 380 650 500 C590 520 540 560 512 610 C484 560 434 520 374 500 C384 380 444 270 512 130Z"
W1="M362 545 C440 570 498 640 498 730 L498 884 L434 884 Q272 884 272 706 C272 650 300 590 362 545Z"
W2="M662 545 C584 570 526 640 526 730 L526 884 L590 884 Q752 884 752 706 C752 650 724 590 662 545Z"
save("D2-三瓣",p(T,L)+p(W1,C)+p(W2,Y))
save("D3-三瓣單色",p(T,C)+p(W1,C)+p(W2,C))
V=lambda y,c:p(f"M100 {y-150} L512 {y+60} L924 {y-150} L924 1100 L100 1100Z",c)
save("D4-疊V",clip(p(BODY,L)+V(400,G)+V(440,C)+V(590,G)+V(630,Y)+V(780,G)+V(820,O)))
# E 有臉
eye=lambda y,d=78:f'<circle cx="{512-d}" cy="{y}" r="34" fill="{G}"/><circle cx="{512+d}" cy="{y}" r="34" fill="{G}"/>'
cap=clip(p(BODY,C)+p("M100 100 L924 100 L924 380 C700 400 600 440 512 500 C424 440 324 400 100 380Z",L))
save("E1-筍臉",cap+eye(620)+ln("M474 700 Q512 736 550 700",G,24))
save("E2-探頭",grp(cap+eye(600),"translate(0 130) translate(512 512) scale(1.12) translate(-512 -512)")+p("M0 850 Q512 770 1024 850 L1024 1024 L0 1024Z",O))
# F 紙張
pg="M300 150 L610 150 L770 310 L770 874 Q770 890 740 890 L284 890 Q254 890 254 860 L254 196 Q254 150 300 150Z"
save("F1-紙上筍影",p(pg,C)+p("M610 150 L770 310 L650 310 Q610 310 610 270Z",Y)+grp(p(BODY,G),"translate(512 590) scale(.56) translate(-512 -512)"))
save("F2-尖頂便條",p("M512 130 L752 430 L752 830 Q752 884 698 884 L326 884 Q272 884 272 830 L272 430Z",C)+p("M512 130 L752 430 L272 430Z",L)+ln("M376 580 L648 580",G,46)+ln("M376 720 L540 720",G,46))
save("F3-對話泡筍",p("M512 120 C590 250 800 390 800 590 Q800 800 600 800 L500 800 L350 920 L370 780 Q224 740 224 590 C224 390 434 250 512 120Z",C)+ln("M400 540 L624 540",G,46)+ln("M400 660 L540 660",G,46))
# G 生長
def mini(x,s,c): return grp(p(BODY,c),f"translate({x} 850) scale({s}) translate(-512 -884)")
save("G1-三株漸高",mini(236,.42,O)+mini(460,.62,Y)+mini(744,.9,C))
save("G2-筍尖放大",grp(clip(p(BODY,L)+V(400,G)+V(440,C)+V(600,G)+V(640,Y)),"translate(512 190) scale(1.55) translate(-512 -130)"))
