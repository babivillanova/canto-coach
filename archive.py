"""Pitch traces and explicitly selected clips. Microphone buffers are otherwise transient."""
from datetime import datetime, timezone
import json
import re
import shutil
import uuid

import numpy as np
from ear import BLOCK, RATE, mp3, observe

VALID = re.compile(r'[0-9a-f]{32}')


def trace(samples):
    frames = samples[:len(samples)//BLOCK*BLOCK].reshape(-1,BLOCK)
    pitch = []
    level = []
    for f in frames:
        db,hz = observe(f)
        pitch.append(round(69+12*np.log2(hz/440),2) if db>-54 and hz>85 else 0)
        level.append(10**(db/40))
    scale = max(.001, np.quantile(level,.98))
    return dict(duration=round(len(samples)/RATE,3),hop=BLOCK/RATE,pitch=pitch,
                wave=[min(100,round(v*95/scale)) for v in level])


def save(samples,index,scope,root):
    if index<0:
        raise ValueError('Invalid phrase')
    if shutil.disk_usage(root.parent).free < 128*2**20:
        raise OSError('Low disk space')
    info = trace(samples)
    data = mp3(samples)
    key = uuid.uuid4().hex
    info.update(key=key,index=index,scope=scope,created=datetime.now(timezone.utc).isoformat(),
                src='/media/'+key+'.mp3',times={str(index):[0,info['duration']]})
    root.mkdir(exist_ok=True)
    with (root/(key+'.mp3')).open('xb') as f:
        f.write(data)
    with (root/(key+'.json')).open('x',encoding='utf8') as f:
        json.dump(info,f,separators=(',',':'))
    return info


def recordings(root):
    items = []
    for f in root.glob('*.json'):
        if VALID.fullmatch(f.stem) and f.with_suffix('.mp3').is_file():
            try:
                items.append(json.loads(f.read_text(encoding='utf8')))
            except (ValueError,OSError):
                continue
    return sorted(items,key=lambda s:s['created'],reverse=True)


def piano_note(midi):
    """An isolated, softly struck piano key for pitch support."""
    from ear import wav
    if not 36<=midi<=95:
        raise ValueError('Out of range')
    t=np.arange(int(RATE*1.65))/RATE
    base=440*2**((midi-69)/12)
    wave=np.zeros_like(t)
    for n,weight in enumerate([1,.54,.29,.15,.12,.095,.05,.038,.025,.02],1):
        hz=base*n*(1+.000075*(n*n-1))
        if hz>10000:
            break
        angle=t*2*np.pi*hz
        wave+=weight*(.65*np.sin(angle)+.35*np.sin(angle*1.0009))*np.exp(-(1.7+n*.66)*t)
    wave+=np.random.default_rng(midi).normal(0,.026,len(t))*np.exp(-t*75)
    wave*=(1-np.exp(-t*420))*np.minimum(1,(1.65-t)*9)
    return wav(.38*wave/np.max(np.abs(wave)))
