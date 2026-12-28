"""把定稿鋪到所有平台：照現有檔名與尺寸原地覆寫。跑法：python -X utf8 .icon/tools/ship.py"""
import importlib.util,re,shutil,subprocess,tempfile
from pathlib import Path
from PIL import Image,ImageDraw
R=Path(__file__).resolve().parents[2]; T=Path(__file__).parent
def load(n):
    s=importlib.util.spec_from_file_location(n,T/f"{n}.py");m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
lab,fin=load("icon_lab"),load("final")
MAIN,SMALL=fin.svg(18,*fin.COL),fin.svg(34,*fin.COL)
sq=lambda n:lab.render(SMALL if n<=24 else MAIN,n)          # 滿版方形
rd=lambda n:lab.rounded(sq(n))                               # 圓角
def mac(n):                                                  # Apple 網格：1024 裡放 824，四周留透明
    k=max(1,round(n*824/1024)); o=Image.new("RGBA",(n,n)); o.alpha_composite(rd(k),((n-k)//2,)*2); return o
def circ(n):
    m=Image.new("L",(n*4,n*4));ImageDraw.Draw(m).ellipse((0,0,n*4-1,n*4-1),fill=255);o=sq(n);o.putalpha(m.resize((n,n),Image.LANCZOS));return o
def fg(n):                                                   # Android 前景：主體縮進安全區
    g=re.sub(r'<rect id="bg"[^>]*/>','',MAIN).replace('<g id=','<g transform="translate(512 512) scale(.62) translate(-512 -507)"><g id=').replace('</g></svg>','</g></g></svg>')
    return lab.render(g,n)
I=R/"desktop/src-tauri/icons"
for p in I.rglob("*.png"):
    n=Image.open(p).size[0]; s=p.as_posix()
    im=sq(n).convert("RGB") if "/ios/" in s else fg(n) if "foreground" in s else circ(n) if "_round" in s else rd(n)
    im.save(p,optimize=True)
x=I/"android/values/ic_launcher_background.xml"; x.write_text(x.read_text(encoding="utf-8").replace("#FFFFFF",fin.COL[0]),encoding="utf-8")
ns=[16,24,32,48,64,256]; fr=[rd(n) for n in ns]
fr[-1].save(I/"icon.ico",sizes=[(n,n) for n in ns],append_images=fr[:-1])
# icns 用 tauri CLI 轉（PIL 寫的缺 16、32 的 @1x）。只取它的 icns，其餘照上面自己產的
with tempfile.TemporaryDirectory() as d:
    mac(1024).save(Path(d)/"mac.png")
    subprocess.run(f'npx --yes @tauri-apps/cli@2 icon "{d}/mac.png" -o "{d}/out"',shell=True,check=True,capture_output=True)
    shutil.copyfile(Path(d)/"out/icon.icns",I/"icon.icns")
sq(1024).convert("RGB").save(R/"desktop/app-icon.png",optimize=True)
P=R/"frontend/public"; sq(1024).convert("RGB").save(P/"sunji-icon-1024.png",optimize=True); rd(256).save(P/"sunji-mark.png",optimize=True); (P/"sunji-icon.svg").write_text(MAIN+"\n",encoding="utf-8")
for n in (16,48,128): rd(n).save(R/f"chrome-extension/icons/icon{n}.png",optimize=True)
h=R/"desktop/ui/loading.html"; t=h.read_bytes().decode("utf-8")
inner=MAIN[MAIN.index("<clipPath"):].replace('height="1024" fill','height="1024" rx="229" fill',1)
t,c=re.subn(r'<svg class="mark".*?</svg>',lambda m:'<svg class="mark" viewBox="0 0 1024 1024" aria-label="筍記">'+inner,t,flags=re.S); assert c==1
h.write_bytes(t.encode("utf-8"))
