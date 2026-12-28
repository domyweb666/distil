import sys,importlib.util
from pathlib import Path
from PIL import Image,ImageDraw
sp=importlib.util.spec_from_file_location("l",Path(__file__).with_name("icon_lab.py"));l=importlib.util.module_from_spec(sp);sp.loader.exec_module(l)
out,cols,*fs=sys.argv[1:];cols=int(cols);w,h=250,300
W=Image.new("RGB",(cols*w,-(-len(fs)//cols)*h),"#F2F2F2");d=ImageDraw.Draw(W)
for i,f in enumerate(fs):
    s=Path(f).read_text(encoding="utf-8");x,y=i%cols*w+15,i//cols*h+15
    a=l.rounded(l.render(s,170));W.paste(a,(x,y),a)
    for px,yy in((32,0),(20,45),(16,75)):
        b=l.rounded(l.render(s,px));W.paste(b,(x+182,y+yy),b)
    d.text((x,y+185),Path(f).stem,fill="#000",font=l.font(22))
W.save(out)
