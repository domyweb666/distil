"""D1「斜包三層」定稿：主版、小尺寸版（縫加寬，給 24px 以下）、單色版。"""
from pathlib import Path
OUT=Path(__file__).resolve().parents[1]/"04-定稿"
BODY="M512 130 C602 290 788 500 788 706 Q788 884 616 884 L408 884 Q236 884 236 706 C236 500 422 290 512 130Z"
def svg(g, bg, tip, mid, base, uid="s"):
    # g = 縫的半寬。三段各自是獨立形狀，中間透出背景
    seg1=f"M0 0 L1024 0 L1024 {40-g} C760 {250-g} 520 {470-g} 100 {585-g} L0 {585-g}Z"
    seg2=f"M100 {585+g} C520 {470+g} 760 {250+g} 1024 {40+g} L1024 {960-g} C800 {760-g} 560 {640-g} 100 {585-g}Z"
    seg3=f"M0 {585+g} L100 {585+g} C560 {640+g} 800 {760+g} 1024 {960+g} L1024 1024 L0 1024Z"
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024"><clipPath id="{uid}"><path d="{BODY}"/></clipPath>'
      f'<rect id="bg" width="1024" height="1024" fill="{bg}"/><g id="layer-shoot" clip-path="url(#{uid})">'
      f'<path d="{seg1}" fill="{tip}"/><path d="{seg2}" fill="{mid}"/><path d="{seg3}" fill="{base}"/></g></svg>')
COL=("#2F6B1F","#B7DC6A","#FFF3D6","#F6C65B")
if __name__=="__main__":
    for n,s in {"筍記-主版":svg(18,*COL),"筍記-小尺寸":svg(34,*COL),"筍記-單色":svg(18,"#2A2A2A","#FFFFFF","#FFFFFF","#FFFFFF")}.items():
        (OUT/f"{n}.svg").write_text(s+"\n",encoding="utf-8")
