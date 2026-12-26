"""Combine the three existing workflow animations into one synchronized row.

Requires Pillow. The single image cannot wrap into two rows in a README.
Input contains the three named GIFs and their PNG stills. Output must be new.
"""
from pathlib import Path
from bisect import bisect_right
from PIL import Image,ImageChops
import argparse,json

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--input',type=Path,required=True)
p.add_argument('--output',type=Path,required=True)
a=p.parse_args()
assert not a.output.exists(), 'Use a new output directory'
names=['reuse-a-fix','read-the-useful-part','carry-reviewed-knowledge']
tracks=[]; boundaries={0}; periods=[]
for name in names:
    frames=[]; starts=[]; elapsed=0
    with Image.open(a.input/(name+'.gif')) as source:
        assert source.size==(600,620) and source.info['loop']==1
        for k in range(source.n_frames):
            source.seek(k);starts.append(elapsed);boundaries.add(elapsed)
            frames.append(source.convert('RGB'))
            elapsed+=source.info['duration']
        assert ImageChops.difference(frames[0],frames[-1]).getbbox() is None
    periods.append(elapsed);tracks.append((starts,frames))
assert len(set(periods))==1
period=periods[0];ticks=sorted(boundaries)
durations=[end-start for start,end in zip(ticks,ticks[1:]+[period])]
assert all(d>=100 for d in durations)
width,height,gap=1836,620,18
def row(images):
    canvas=Image.new('RGB',(width,height),'white')
    for i,img in enumerate(images):canvas.paste(img,(i*(600+gap),0))
    return canvas
rows=[row([frames[bisect_right(starts,t)-1] for starts,frames in tracks]) for t in ticks]
palette_canvas=Image.new('RGB',(width,height*len(rows)),'white')
for i,img in enumerate(rows):palette_canvas.paste(img,(0,i*height))
palette=palette_canvas.quantize(colors=192,method=Image.Quantize.MEDIANCUT)
encoded=[img.quantize(palette=palette,dither=Image.Dither.NONE) for img in rows]
a.output.mkdir(parents=True,exist_ok=False)
gif=a.output/'three-use-cases.gif'
with gif.open('xb') as f:
    encoded[0].save(f,format='GIF',save_all=True,append_images=encoded[1:],duration=durations,loop=1,optimize=True,disposal=1)
stills=[]
for name in names:
    with Image.open(a.input/(name+'.png')) as image:stills.append(image.convert('RGB'))
with (a.output/'three-use-cases.png').open('xb') as f:row(stills).save(f,format='PNG',optimize=True)
with Image.open(gif) as check:
    assert check.size==(width,height) and check.info['loop']==1
    first=check.convert('RGB');elapsed=0
    for k in range(check.n_frames):check.seek(k);elapsed+=check.info['duration']
    assert elapsed==period and ImageChops.difference(first,check.convert('RGB')).getbbox() is None
report={'size':[width,height],'period_ms':period,'plays':2,'bytes':gif.stat().st_size,'fixed_columns':3}
with (a.output/'checks.json').open('x',encoding='utf8') as f:json.dump(report,f,indent=2)
print(json.dumps(report))
