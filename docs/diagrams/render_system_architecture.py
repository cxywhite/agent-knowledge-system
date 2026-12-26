"""Render the documented system paths. Run with a new output directory.

Usage: python render-system-architecture.py OUTPUT_DIRECTORY
Requires matplotlib. Existing outputs are never overwritten.
"""
from pathlib import Path
import argparse
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch
from matplotlib.path import Path as MPath

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('output', type=Path)
out = parser.parse_args().output
out.mkdir(parents=True, exist_ok=True)
targets = [out / ('system-architecture.' + ext) for ext in ('svg', 'pdf', 'png')]
if any(p.exists() for p in targets):
    raise SystemExit('Choose a new output directory; existing figures are preserved.')

plt.rcParams.update({'font.family':'DejaVu Sans', 'font.size':9,
                     'pdf.fonttype':42, 'svg.fonttype':'none'})
fig, ax = plt.subplots(figsize=(7.2, 8.0))
fig.subplots_adjust(0, 0, 1, 1)
ax.set(xlim=(0,7.2), ylim=(8.0,0)); ax.axis('off')
ink='#192C3D'; muted='#42566A'; blue='#28628A'; green='#297467'
texts=[]
def label(x,y,s,size=9,color=ink,weight='normal',ha='center'):
    t=ax.text(x,y,s,ha=ha,va='center',fontsize=size,color=color,
              weight=weight,linespacing=1.35)
    texts.append(t)
    return t
def box(x,y,w,h,title,detail='',color=blue,fill='#F1F6FA',dashed=False):
    ax.add_patch(FancyBboxPatch((x,y),w,h,boxstyle='round,pad=0.015,rounding_size=0.06',
                 linewidth=.85,edgecolor=color,facecolor=fill,
                 linestyle=(0,(4,3)) if dashed else '-'))
    label(x+w/2,y+h/2-(.10 if detail else 0),title,9.5,weight='medium')
    if detail: label(x+w/2,y+h/2+.135,detail,8,color=muted)
def line(points,color=muted,dashed=False):
    path=MPath(points,[MPath.MOVETO]+[MPath.LINETO]*(len(points)-1))
    ax.add_patch(FancyArrowPatch(path=path,arrowstyle='-|>',mutation_scale=9,
                 linewidth=1,color=color,linestyle=(0,(4,3)) if dashed else '-'))

box(.70,.20,5.80,.62,'Codex / DSH','Existing clients use locally configured entry points')
box(.70,1.05,5.80,.62,'Fixed local adapter','CLI / JSON contract and role-specific capabilities')
line([(3.6,.82),(3.6,1.05)])
label(2.0,1.96,'RETRIEVE AND USE',9,color=blue,weight='bold')
label(5.2,1.96,'REVIEW AND PRESERVE',9,color=green,weight='bold')
left=.70; right=3.90; w=2.60; h=.61
ys=[2.19,3.04,3.89,4.74,5.59]
leftnodes=[('Authorize the query','Identity, scope and visibility'),
           ('Find candidates','Daily lexical index · derived view'),
           ('Check the selected record','Current revision and disputes'),
           ('Judge supporting evidence','Agent checks source and conditions'),
           ('Apply to the current task','Retain the source and revision')]
rightnodes=[('Prepare an archive candidate','Explicit, authorized submission'),
            ('Review before writing','Owner or trusted maintenance'),
            ('Preserve versioned records','Authoritative local knowledge'),
            ('Build a reviewed package','Only approved material is included'),
            ('Read on another node','Independent local reader')]
for x,nodes,col,fill in [(left,leftnodes,blue,'#F1F6FA'),(right,rightnodes,green,'#F0F7F4')]:
    for y,(title,detail) in zip(ys,nodes): box(x,y,w,h,title,detail,col,fill)
    for a,b in zip(ys,ys[1:]): line([(x+w/2,a+h),(x+w/2,b)],col)
ax.plot([2.,2.],[1.67,1.81],color=blue,linewidth=1)
ax.plot([5.2,5.2],[1.67,1.81],color=green,linewidth=1)
line([(2.,2.09),(2.,2.19)],blue)
line([(5.2,2.09),(5.2,2.19)],green)
line([(right,4.195),(left+w,4.195)],muted)
label(3.50,3.99,'read',7.5,color=muted)
line([(.70,5.895),(.34,5.895),(.34,.51),(.70,.51)],blue)
label(.17,3.21,'reuse in the next task',8,color=blue).set_rotation(90)

label(3.6,6.53,'SEPARATE RESEARCH AND PLANNED EXTENSIONS',8.5,weight='bold',color=muted)
box(.70,6.79,1.82,.77,'Vector / hybrid','Research evaluation',color=muted,fill='#FAFAFA',dashed=True)
box(2.69,6.79,1.82,.77,'Session trees','Isolated prototype',color=muted,fill='#FAFAFA',dashed=True)
box(4.68,6.79,1.82,.77,'Peer requests','Planned route',color=muted,fill='#FAFAFA',dashed=True)

fig.canvas.draw()
renderer=fig.canvas.get_renderer()
canvas=fig.bbox
for t in texts:
    bb=t.get_window_extent(renderer)
    assert canvas.contains(bb.x0,bb.y0) and canvas.contains(bb.x1,bb.y1), t.get_text()
for target in targets:
    fig.savefig(target,dpi=240,facecolor='white',metadata={'Creator':'Agent Knowledge System'})
svg = targets[0]
svg.write_bytes(('\n'.join(line.rstrip() for line in svg.read_text(encoding='utf-8').splitlines()) + '\n').encode('utf-8'))
plt.close(fig)
print('Created SVG, PDF and PNG; all text lies inside the canvas.')
