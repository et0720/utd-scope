"""Plot a previously exported, centered UTD record without accessing hardware."""
import argparse
import csv
import json
from pathlib import Path
import statistics
import math
import os

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('folder',type=Path)
    p.add_argument('--edges-ms',nargs=3,type=float,metavar=('RISE','DROP','RECOVER'))
    a=p.parse_args()
    folder=a.folder
    target=folder/('annotated.png' if a.edges_ms else 'wave.png')
    if target.exists():
        raise FileExistsError(target)
    with (folder/'wave.csv').open(encoding='utf-8-sig',newline='') as file:
        data=list(csv.DictReader(file))
    if not data or not data[0]['from_center_ms']:
        p.error('No calibrated time grid. Verify timebase and pretrigger position.')
    t=[float(r['from_center_ms']) for r in data]
    x=[float(r['CH1_V']) for r in data]
    step=t[1]-t[0]
    if not step>0 or not all(map(math.isfinite,x)):
        p.error('Bad waveform')
    info={'max_V':max(x),'min_V':min(x),'peak_ms':t[x.index(max(x))]}
    os.environ.setdefault('MPLCONFIGDIR',str(folder.resolve()/'.mpl-cache'))
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig,ax=plt.subplots(figsize=(11,5),dpi=140,layout='constrained')
    ax.plot(t,x,color='#63abb8',lw=.7,label='CH1')
    k=10
    avg=lambda y:[statistics.fmean(y[i:i+k]) for i in range(0,len(y),k)]
    ax.plot(avg(t),avg(x),color='#005769',lw=1.45,label=f'{k*step:.4g} ms block mean')
    ax.scatter(info['peak_ms'],max(x),c='#b83716',s=27,zorder=4,label=f'Max {max(x):.3f} V')
    if a.edges_ms:
        start,drop,back=a.edges_ms
        if not t[0]<=start<drop<back<=t[-1] or drop-start<2:
            p.error('Check edge order and limits (ms relative to center)')
        tail=[v for u,v in zip(t,x) if drop-2<=u<drop]
        if len(tail)<2:
            p.error('Insufficient samples in 2 ms window')
        info.update(rise_ms=round(drop-start,6),discharge_ms=round(back-drop,6),
                    last_2ms_mean_V=round(statistics.fmean(tail),6))
        ax.axvspan(start,drop,alpha=.09,color='#007e64',label=f'Rise {drop-start:g} ms')
        ax.axvspan(drop,back,alpha=.12,color='#c46000',label=f'Discharge {back-drop:g} ms')
    ax.grid(alpha=.19)
    ax.legend(ncol=3,loc='lower center',bbox_to_anchor=(.5,1),frameon=False)
    ax.set(xlabel='Time from record center (ms)',ylabel='CH1 (V)')
    fig.savefig(target)
    print(json.dumps(info),target)

if __name__=='__main__':
    main()
