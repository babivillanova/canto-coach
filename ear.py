"""Short-term acoustic observations. Pitch is informational, never used to label speech."""
import io
import subprocess
import wave
from collections import deque

import numpy as np

RATE = 24000
BLOCK = 960


def observe(block):
    x = block[::2].astype(np.float64)
    x -= x.mean()
    rms = np.sqrt(np.mean(x*x))
    db = float(20*np.log10(rms + 1e-9))
    if db < -65:
        return db, 0
    # Normalized autocorrelation over the overlapping part of each lag.
    power = np.r_[0, np.cumsum(x*x)]
    k = np.arange(165)
    corr = 2 * np.correlate(x, x, "full")[len(x)-1:len(x)+len(k)-1]
    corr /= power[-1] - power[k] + power[len(x)-k] + 1e-14
    peaks = np.flatnonzero((corr[1:-1] > corr[:-2]) & (corr[1:-1] >= corr[2:]))+1
    peaks = peaks[peaks >= 13]
    if len(peaks) == 0:
        return db, 0
    usable = peaks[corr[peaks] >= max(.64, .90*max(corr[peaks]))]
    if len(usable) == 0:
        return db, 0
    i = int(usable[0])
    l, m, r = corr[i-1:i+2]
    lag = i + .5*(l-r)/(l-2*m+r)
    return db, round(RATE / (2*lag), 1)


def wav(samples):
    out = io.BytesIO()
    with wave.open(out, 'wb') as f:
        f.setparams((1,2,RATE,0,'NONE','NONE'))
        f.writeframes((samples.clip(-1,1)*32767).astype('<i2').tobytes())
    return out.getvalue()


def ffmpeg():
    from imageio_ffmpeg import get_ffmpeg_exe
    return get_ffmpeg_exe()


def mp3(samples):
    return subprocess.check_output([ffmpeg(),'-loglevel','error','-i','pipe:0',
         '-ar','24000','-b:a','80k','-f','mp3','pipe:1'],input=wav(samples),timeout=45)


def describe(samples):
    track = []
    for i in range(0,len(samples)-BLOCK+1,BLOCK):
        db,hz = observe(samples[i:i+BLOCK])
        track.append((round(db),hz))
    # Summarize clean portions in 120 ms groups. Unvoiced bins remain blank.
    rows = []
    for i in range(0,len(track),3):
        group = track[i:i+3]
        pitches = [f for db,f in group if f]
        rows.append([round(float(np.median(pitches))) if len(pitches)>1 else 0,
                     int(max(v for v,f in group))])
    return rows


class Ears:
    """Use the room floor and several voiced frames to open, with a softer release."""

    def __init__(self, mode='near', calibrate=False):
        self.mode = mode
        self.max_blocks = 500
        self.pause_blocks = 28
        self.quick = False
        self.floor = deque(maxlen=240)
        self.calibration = 30 if calibrate else 0
        self.clear()

    def clear(self):
        self.head = deque(maxlen=13)
        self.blocks = []
        self.quiet = 0
        self.attack = deque(maxlen=7)
        self.voiced = 0
        self.run = 0
        self.held = False
        self.pending = None

    def release_blocks(self):
        if not self.quick or self.pause_blocks != 28 or self.mode == 'soft':
            return self.pause_blocks
        # Preserve a breath inside a sung line. Never shorten a verse or full take.
        return 18 if self.held or len(self.blocks)-self.quiet >= 50 else 11

    def feed(self, a):
        db, hz = observe(a)
        if self.calibration:
            self.calibration -= 1
            self.floor.append(db)
            return dict(kind='level',db=round(db),hz=0,active=False,pause=0,
                        calibrating=self.calibration),None
        ambient = sorted(self.floor)[len(self.floor)//5] if self.floor else -60
        # Quantiles suppress sporadic sounds. A minimum level keeps distant speech
        # from opening the gate in a silent room after OS noise suppression.
        margin, minimum, ceiling = {
            'soft': (4, -63, -43), 'near': (7, -52, -37), 'focus': (10,-44,-32)
        }[self.mode]
        threshold = min(ceiling, max(minimum, ambient + margin))
        strong = hz > 0 and db >= threshold
        sustain = (hz > 0 and db >= max(ambient+2,threshold-6)) or db >= threshold+4
        if not self.blocks and not strong:
            self.floor.append(db)
        clip = None
        if not self.blocks:
            self.head.append(a)
            self.attack.append(strong)
            if sum(self.attack) >= (2 if self.mode == 'soft' else 3):
                self.blocks = list(self.head)
                self.head.clear()
                self.voiced = sum(self.attack)
        else:
            self.blocks.append(a)
            self.voiced += int(strong)
            self.run = self.run+1 if sustain and hz else 0
            self.held |= self.run >= 10
            self.quiet = 0 if sustain else self.quiet+1
            if sustain:
                self.pending = None
            if self.quiet >= self.release_blocks() or len(self.blocks) >= self.max_blocks:
                usable = len(self.blocks)-self.quiet
                if self.voiced >= (2 if self.mode == 'soft' else 4):
                    clip = np.concatenate(self.blocks[:usable+6])
                self.clear()
        return dict(kind='level',db=round(db),hz=hz if sustain else 0,
                    active=bool(self.blocks),pause=self.quiet,threshold=round(threshold)),clip
