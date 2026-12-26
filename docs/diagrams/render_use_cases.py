"""Draw three sourced workflow illustrations for the repository front page.

Requires Pillow. Uses Windows Segoe UI by default, or --font and --bold-font.
Example: python render_use_cases.py --output NEW_DIRECTORY
The storyboard illustrates documented behavior. It does not execute the product.
Existing outputs are preserved. All text and numbers originate in the nearby guide.
"""
from pathlib import Path
from functools import lru_cache
from PIL import Image, ImageDraw, ImageFont, ImageColor
import argparse, math, json, hashlib
ap=argparse.ArgumentParser(description=__doc__)
ap.add_argument('--output',type=Path,required=True)
ap.add_argument('--font',default='C:/Windows/Fonts/segoeui.ttf')
ap.add_argument('--bold-font',default='C:/Windows/Fonts/seguisb.ttf')
ap.add_argument('--stills-only',action='store_true')
args=ap.parse_args()
args.output.mkdir(parents=True,exist_ok=False)
W,H,S=600,620,2
INK='#142C3C'; MUTED='#4B6072'; EDGE='#D9E2E8'; WHITE='#FFFFFF'
COLORS=['#255ED6','#147864','#7755B7']
PALES=['#EFF4FF','#EEF7F3','#F4F0FA']
NAMES=['reuse-a-fix','read-the-useful-part','carry-reviewed-knowledge']
HEADS=['Fix your environment','Find answers in reports','Take knowledge with you']
EYEBROWS=['ACROSS SESSIONS','LESS TO READ','ACROSS DEVICES']
DRAWN=[]
def rgb(c):return ImageColor.getrgb(c)
def mix(a,b,t):
    t=max(0,min(1,t))
    return tuple(round(x*(1-t)+y*t) for x,y in zip(rgb(a) if isinstance(a,str) else a,rgb(b) if isinstance(b,str) else b))
def ease(t):
    t=max(0,min(1,t))
    return t*t*(3-2*t)
def point(x,y):return round(x*S),round(y*S)
@lru_cache(None)
def font(sz,bold=False):return ImageFont.truetype(args.bold_font if bold else args.font,round(sz*S))
def text(x,y,s,size=26,c=INK,bold=False,anchor='lm'):
    f=font(size,bold)
    bb=d.textbbox(point(x,y),s,font=f,anchor=anchor)
    assert bb[0]>=0 and bb[1]>=0 and bb[2]<W*S and bb[3]<H*S,(s,bb)
    d.text(point(x,y),s,font=f,anchor=anchor,fill=c)
def box(x,y,w,h,fill=WHITE,stroke=None,r=14,sw=1.5):
    d.rounded_rectangle([point(x,y),point(x+w,y+h)],radius=round(r*S),fill=fill,outline=stroke,width=round(sw*S))
def line(pts,c=EDGE,width=2):
    d.line([point(x,y) for x,y in pts],fill=c,width=round(width*S),joint='curve')
def dot(x,y,r,c,outline=None):
    d.ellipse([point(x-r,y-r),point(x+r,y+r)],fill=c,outline=outline,width=S*2)
def check(x,y,c=WHITE,s=1):
    line([(x-8*s,y),(x-2*s,y+6*s),(x+10*s,y-8*s)],c,3*s)
def packet(x,y,c):
    box(x-12,y-15,24,30,WHITE,c,3,1.5)
    for dy in [-6,0,6]:line([(x-6,y+dy),(x+6,y+dy)],c,1.5)
def arrow(pts,c=EDGE,progress=None):
    line(pts,c,2.5)
    x,y=pts[-1];px,py=pts[-2];a=math.atan2(y-py,x-px)
    line([(x-10*math.cos(a-.55),y-10*math.sin(a-.55)),(x,y),(x-10*math.cos(a+.55),y-10*math.sin(a+.55))],c,2.5)
    if progress is not None:
        lengths=[math.dist(a,b) for a,b in zip(pts,pts[1:])]
        rest=sum(lengths)*max(0,min(1,progress))
        for i,dist in enumerate(lengths):
            if rest<=dist:
                p,q=pts[i:i+2];f=rest/dist if dist else 0
                packet(p[0]+(q[0]-p[0])*ease(f),p[1]+(q[1]-p[1])*ease(f),c);break
            rest-=dist
def lock(x,y,c=MUTED):
    d.arc([point(x-7,y-15),point(x+7,y+3)],180,360,fill=c,width=S*2)
    box(x-11,y-6,22,18,c,r=4)
    dot(x,y+1,2,WHITE)
def document(x,y,w=128,h=145,c=COLORS[0],selected=False):
    # Offset pages make the source document recognizable before its label.
    box(x+9,y-7,w,h,'#EDF1F5',EDGE,6)
    box(x,y,w,h,WHITE,c if selected else EDGE,6,2)
    line([(x+17,y+26),(x+w-22,y+26)],c,4)
    for i in range(4):
        yy=y+52+i*20
        if selected and i==1:box(x+12,yy-7,w-24,15,PALES[1],r=3)
        line([(x+17,yy),(x+w-(27 if i%2 else 19),yy)],c if selected and i==1 else EDGE,3)
def computer(x,y,w,h,c,kind='laptop'):
    box(x,y,w,h,WHITE,c,8,2)
    if kind=='laptop':
        line([(x-9,y+h+9),(x+w+9,y+h+9)],c,5)
    else:
        line([(x+w/2,y+h),(x+w/2,y+h+13)],c,3)
        line([(x+w/2-24,y+h+13),(x+w/2+24,y+h+13)],c,3)
def stage_info(t):
    if t<2.4:return 0
    if t<5:return 1
    if t<8:return 2
    return 3
def fix(t,c):
    stage=stage_info(t)
    box(28,131,544,64,WHITE,EDGE,14)
    dot(56,163,11,PALES[0],c)
    text(81,163,'DSH install failed. Seen this before?',24)
    document(46,237,168,151,c,stage>=1)
    box(60,248,140,125,WHITE,r=0)
    text(130,266,'Past finding',24,c,True,'mm')
    # Redraw document body with source-specific content.
    box(60,282,140,92,WHITE,r=0)
    text(130,310,'Old Node',24,INK,True,'mm')
    text(130,345,'conda / PATH',20,MUTED,False,'mm')
    active=mix(EDGE,c,ease((t-2.4)/.8))
    arrow([(231,310),(333,310)],active,(t-2.4)/.8 if 2.4<t<3.2 else None)
    text(282,280,'lookup',22,MUTED,False,'mm')
    computer(350,246,197,128,c)
    text(448,272,'New session',24,c,True,'mm')
    if stage<2:
        for k,l in enumerate([112,94,120]):line([(375,307+k*16),(375+l,307+k*16)],EDGE,3)
    else:
        text(369,311,'Check Node',23,INK,True)
        text(369,340,'Check PATH',23,INK,True)
    text(300,423,['Keep the installation lesson','Search the saved DSH experience','Read the cause and environment','Check which Node actually runs'][stage],24,c,True,'mm')
    result=['A setup problem worth remembering','Old Node can still take precedence','conda may reorder your PATH','Check PATH after conda initialization']
    text(54,514,result[stage],26,INK,True)
    text(54,550,['Linux · DSH 0.2.2 series','Compare with this shell and version','Check the current shell first','Recorded requirement: Node >= 24.9.0'][stage],23,MUTED)
def reading(t,c):
    stage=stage_info(t)
    box(28,131,544,64,WHITE,EDGE,14)
    text(54,163,'Granite or Jina: faster on CPU?',27)
    for i,title in enumerate(['Retrieval quality','CPU query time','Memory use']):
        y=235+i*49
        chosen=stage>=1 and i==1
        box(37,y,228,40,PALES[1] if chosen else WHITE,c if chosen else EDGE,7)
        text(52,y+20,title,23,c if chosen else MUTED,chosen)
    line([(24,236),(24,373)],EDGE,2)
    text(159,213,'Report index',23,MUTED,False,'mm')
    active=mix(EDGE,c,ease((t-2.4)/.8))
    arrow([(279,304),(310,304)],active,(t-2.4)/.8 if 2.4<t<3.2 else None)
    document(326,235,231,145,c,stage>=2)
    box(337,247,209,120,WHITE,r=0)
    text(442,266,'Median query time',22,c,True,'mm')
    if stage>=2:
        text(342,310,'Granite',23,INK,True)
        text(540,310,'53 ms',23,INK,True,'rm')
        text(342,345,'Jina',23,MUTED)
        text(540,345,'1,119 ms',23,MUTED,False,'rm')
    else:
        for yy in [309,343]:line([(348,yy),(530,yy)],EDGE,3)
    text(300,423,['Start with a question about the report','Find the CPU timing section','Read both timings and their settings','Answer with a source you can open'][stage],24,c,True,'mm')
    text(54,514,['Search the report by your question','Skip straight to the relevant section','Compare on the same CPU workload','Granite was faster in this CPU test'][stage],26,INK,True)
    text(54,550,['The report stays in its original project','Keep the source reference attached','140 knowledge records · median times','Read the passage, follow the source'][stage],23,MUTED)
def sharing(t,c):
    stage=stage_info(t)
    box(28,131,544,64,WHITE,EDGE,14)
    text(54,163,'I need that guide on another node.',26)
    computer(38,244,166,107,c)
    text(121,218,'Your laptop',24,INK,True,'mm')
    text(121,275,'Local store',23,MUTED,False,'mm')
    lock(121,319,c)
    computer(397,244,166,107,c,'desktop')
    text(480,218,'Other node',24,INK,True,'mm')
    text(480,275,'Local reader',23,MUTED,False,'mm')
    if stage>=2:
        dot(480,319,17,c);check(480,319,s=.85)
    else:
        line([(434,315),(527,315)],EDGE,3);line([(447,330),(514,330)],EDGE,3)
    active=mix(EDGE,c,ease((t-2.4)/.8))
    arrow([(217,299),(263,299)],active,(t-2.4)/.8 if 2.4<t<3.2 else None)
    arrow([(338,299),(384,299)],c if stage>=2 else EDGE,(t-5)/.8 if 5<t<5.8 else None)
    # Compact reviewed packet in the delivery lane.
    box(272,266,57,68,PALES[2],c,7,2)
    line([(284,281),(316,281)],c,2)
    check(300,307,c,.85)
    text(300,389,'Reviewed package',24,c,True,'mm')
    text(300,423,['Choose a guide you can share','Review and package selected content','Deliver, verify, then search locally','Use the guide on the new node'][stage],24,c,True,'mm')
    text(54,514,['You choose what travels','Only approved material is packaged','The destination checks the package','Same guide. Another workday.'][stage],26,INK,True)
    text(54,550,['Private records remain local','Offline delivery · explicit review','Then read the shared local copy','Your private records stay on your node'][stage],24,MUTED)
def frame(which,t):
    global im,d
    c=COLORS[which]; pale=PALES[which]
    im=Image.new('RGB',(W*S,H*S),WHITE);d=ImageDraw.Draw(im)
    box(1,1,W-2,H-2,'#FCFDFE',EDGE,22,1)
    text(28,36,EYEBROWS[which],21,c,True)
    text(28,85,HEADS[which],35,INK,True)
    box(28,475,544,101,pale,r=14)
    [fix,reading,sharing][which](t,c)
    stage=stage_info(t)
    for i in range(4):
        x=28+i*140
        box(x,598,124,4,c if i<=stage else EDGE,r=2)
    return im.resize((W,H),Image.Resampling.LANCZOS)
def savepng(im,path):
    with path.open('xb') as f:im.save(f,format='PNG',optimize=True)
stills=[frame(i,9) for i in range(3)]
for name,im in zip(NAMES,stills):savepng(im,args.output/(name+'.png'))
for t in [0,3.5,6.5,9]:
    sheet=Image.new('RGB',(W*3+48,H+24),WHITE)
    for i in range(3):sheet.paste(frame(i,t),(12+i*(W+12),12))
    savepng(sheet,args.output/f"proof-{str(t).replace('.','-')}.png")
savepng(sheet.resize((1232,430),Image.Resampling.LANCZOS),args.output/'overview.png')
if not args.stills_only:
    # 100 ms motion steps plus reading holds. The last state comes first.
    # GIFs repeat twice, then rest on the complete result. No flashing or audio.
    timeline=[(9,1800),(0,2200)]
    timeline += [(2.4+i*.1,100) for i in range(9)]
    timeline += [(3.4,1700)]
    timeline += [(5+i*.1,100) for i in range(9)]
    timeline += [(6,2100)]
    timeline += [(8+i*.1,100) for i in range(7)]
    timeline += [(9,3800)]
    catalog={}
    for i,name in enumerate(NAMES):
        frames=[frame(i,t) for t,dur in timeline]
        # A palette shared across frames prevents color flicker.
        pal=Image.new('RGB',(W,H*4),WHITE)
        for j,t in enumerate([0,3.5,6.5,9]):pal.paste(frame(i,t),(0,j*H))
        pal=pal.quantize(colors=128,method=Image.Quantize.MEDIANCUT)
        frames=[f.quantize(palette=pal,dither=Image.Dither.NONE) for f in frames]
        path=args.output/(name+'.gif')
        with path.open('xb') as f:
            frames[0].save(f,format='GIF',save_all=True,append_images=frames[1:],
                          duration=[dur for t,dur in timeline],loop=1,optimize=True,disposal=1)
        with Image.open(path) as gif:
            dur=0
            for k in range(gif.n_frames):
                gif.seek(k);dur+=gif.info['duration']
            assert gif.size==(W,H)
            assert gif.info.get('loop')==1
            catalog[name]={'frames':gif.n_frames,'cycle_ms':dur,'bytes':path.stat().st_size,
                           'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
        print(name,catalog[name])
    with (args.output/'assets.json').open('x',encoding='utf8') as f:
        json.dump(catalog,f,indent=2)
