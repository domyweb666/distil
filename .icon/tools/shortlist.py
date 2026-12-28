import importlib.util
from pathlib import Path
from PIL import Image,ImageDraw,ImageOps
R=Path(__file__).resolve().parents[1]
sp=importlib.util.spec_from_file_location("l",R/"tools/icon_lab.py");l=importlib.util.module_from_spec(sp);sp.loader.exec_module(l)
names=["A1-筆尖筍","B1-書長筍","D1-斜包三層","G2-筍尖放大","E1-筍臉"]
rows=[("現在",(R.parent/"frontend/public/sunji-icon.svg").read_text(encoding="utf-8"))]+[(n,(R/f"02-草稿/{n}.svg").read_text(encoding="utf-8")) for n in names]
fam=["E:/茄記/qieji-2.4-select/ios-native/Qieji/Assets.xcassets/AppIcon.appiconset/icon.png","E:/白菜記帳/.icon/05-D金幣魚版/定稿/icon-1024.png","E:/豆鍵/App/Assets.xcassets/AppIcon.appiconset/icon-1024.png"]
H=230;W=Image.new("RGB",(1430,50+H*len(rows)),"#FFFFFF");d=ImageDraw.Draw(W);f=l.font(22);b=l.font(34)
for x,t in((190,"大圖"),(430,"app 左上角"),(680,"16／24／32 px"),(870,"灰階"),(1030,"跟你其他 app 排在一起")):d.text((x,12),t,fill="#666",font=f)
for i,(n,s) in enumerate(rows):
    y=50+i*H; d.line((0,y,1430,y),fill="#DDD"); d.text((16,y+95),n,fill="#000",font=f)
    def P(im,x,yy): W.paste(im,(x,yy),im)
    P(l.rounded(l.render(s,190)),190,y+20)
    d.rounded_rectangle((420,y+70,640,y+160),14,fill="#F7F7F8"); P(l.rounded(l.render(s,56)),440,y+87); d.text((512,y+92),"筍記",fill="#222",font=b)
    for px,x in((16,680),(24,715),(32,758)):P(l.rounded(l.render(s,px)),x,y+115-px//2)
    g=ImageOps.grayscale(l.render(s,100).convert("RGB")).convert("RGBA");P(l.rounded(g),870,y+65)
    ims=[Image.open(q).convert("RGBA").resize((82,82),Image.LANCZOS) for q in fam]; ims.insert(2,l.render(s,82))
    for k,im in enumerate(ims):P(l.rounded(im),1030+k*96,y+74)
W.save(R/"03-篩選/候選比較.png")
