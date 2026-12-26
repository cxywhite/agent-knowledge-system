"""Refine two label regions of the preserved distribution illustration.

Requires Pillow and Segoe UI fonts (or explicit --font and --bold-font).
The original node artwork is preserved pixel for pixel. Writes a new PNG only.
"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageChops
import argparse, hashlib, json

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--input',type=Path,required=True)
parser.add_argument('--output',type=Path,required=True)
parser.add_argument('--font',default='C:/Windows/Fonts/segoeui.ttf')
parser.add_argument('--bold-font',default='C:/Windows/Fonts/seguisb.ttf')
args=parser.parse_args()
assert not args.output.exists(), 'Choose a new output file'
with Image.open(args.input) as original:
    im=original.convert('RGB')
before=im.copy()
assert im.size==(2400,1452), 'Unexpected source dimensions'
draw=ImageDraw.Draw(im)
bg=im.getpixel((0,0)); ink='#102440'; blue='#1740DD'; muted='#49658B'; teal='#007D76'
tile=im.crop((0,0,36,36))
regions=[(236,108,524,252),(1776,40,2399,298),(0,1036,2400,1452)]
for x0,y0,x1,y1 in regions:
    draw.rectangle((x0,y0,x1-1,y1-1),fill=bg)
    if y1<1036:
        # Match the original dotted background and global tile origin.
        for y in range(y0//36*36,y1,36):
            for x in range(x0//36*36,x1,36):
                a,b=max(x,x0),max(y,y0); c,e=min(x+36,x1),min(y+36,y1)
                im.paste(tile.crop((a-x,b-y,c-x,e-y)),(a,b))
draw=ImageDraw.Draw(im)
checks=[]
def text(x,y,value,size,color=ink,bold=False,anchor='ls'):
    f=ImageFont.truetype(args.bold_font if bold else args.font,size)
    bb=draw.textbbox((x,y),value,font=f,anchor=anchor)
    assert bb[0]>=0 and bb[2]<=2400 and bb[1]>=0 and bb[3]<=1452,(value,bb)
    draw.text((x,y),value,font=f,fill=color,anchor=anchor)
    checks.append({'text':value,'baseline':y,'bounds':bb})

# Shared baselines keep both sides of the central knowledge block aligned.
text(244,168,'You decide',48,bold=True)
text(244,230,'what to share',42,muted)
text(1852,168,'Offline packages',48,blue,True)
text(1852,230,'No automatic sync',40,muted)
draw.line([(1778,180),(1832,180)],fill=blue,width=6)
draw.polygon([(1832,180),(1815,169),(1815,191)],fill=blue)

# Current use has one heading and three aligned, equally spaced actions.
text(1200,1107,'You and your agents',48,bold=True,anchor='ms')
for x,label in [(400,'Search locally'),(1200,'Check source & revision'),(2000,'Read selected sections')]:
    text(x,1180,label,40,muted,anchor='ms')

# Center the heading group and both explanation lines within the band.
draw.rounded_rectangle((58,1240,2342,1414),radius=28,fill='#E0F2F1')
heading='Planned peer requests'
heading_font=ImageFont.truetype(args.bold_font,40)
heading_width=draw.textlength(heading,font=heading_font)
group_left=(2400-(118+30+heading_width))/2
for offset in range(0,94,27):
    x=group_left+offset
    draw.line([(x,1271),(x+15,1271)],fill=teal,width=6)
tip=group_left+118
draw.polygon([(tip,1271),(tip-19,1260),(tip-19,1282)],fill=teal)
text(group_left+148,1286,heading,40,teal,True)
text(1200,1335,'Request a section from another node.',38,anchor='ms')
text(1200,1385,'The source checks permissions and revision.',38,muted,anchor='ms')

assert ImageChops.difference(before.crop((0,303,2400,1036)),im.crop((0,303,2400,1036))).getbbox() is None
args.output.parent.mkdir(parents=True,exist_ok=True)
with args.output.open('xb') as f:im.save(f,format='PNG',optimize=True)
print(json.dumps({'size':im.size,'original_node_artwork_unchanged':True,'source_sha256':hashlib.sha256(args.input.read_bytes()).hexdigest(),'labels':checks}))
