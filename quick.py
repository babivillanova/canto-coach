"""Bounded local actions. Ambiguous or late predictions always defer to the instructor."""
import asyncio
import logging
from pathlib import Path
import re
import unicodedata

import numpy as np


_log = logging.getLogger(__name__)


def command(text, score, silence):
    """Only full, explicit requests for the selected note or recording are actionable."""
    if not (score >= -1.55 and silence <= .65) or any(c.isdigit() for c in text):
        return None
    text = unicodedata.normalize('NFD', text.lower())
    words = ' '.join(re.findall(r'[a-z]+', ''.join(c for c in text if not unicodedata.combining(c))))
    if re.fullmatch(r'(?:(?:por favor|professor) )?(?:me da|da|toca|toque|repete|repita|quero ouvir) (?:a )?(?:nota(?: de entrada)?|nota inicial|primeira nota)(?: por favor)?', words):
        return 'note'
    if re.fullmatch(r'(?:(?:por favor|professor) )?(?:toca|toque|repete|repita|quero ouvir|mostra|reproduz|tocca) (?:(?:o|a) )?(?:frase )?original(?: por favor)?', words):
        return 'original'
    if re.fullmatch(r'(?:please )?(?:play|give me|repeat) (?:the )?(?:starting |first )?note(?: please)?',words):
        return 'note'
    if re.fullmatch(r'(?:please )?(?:play|repeat) (?:the )?(?:original|reference)(?: please)?',words):
        return 'original'
    return None


class Commands:
    """Run a short, greedy decode during the silence already in the gate."""
    def __init__(self,lang):
        self.lang=lang
        self.model = None
        self.loading = None
        self.disabled = False
        self.busy = False

    def warm(self):
        if self.loading is None and not self.disabled:
            self.loading = asyncio.create_task(self._warm())

    async def _warm(self):
        try:
            self.model = await asyncio.to_thread(self._load)
        except Exception as exc:
            self.disabled = True
            _log.warning('Optional local commands unavailable (%s)', type(exc).__name__)

    def _load(self):
        home = Path.home()
        cache = home / '.cache/huggingface/hub/models--Systran--faster-whisper-base/snapshots'
        path = next(d for d in cache.glob('*') if (d/'model.bin').is_file() and (d/'tokenizer.json').is_file())
        import ctranslate2 as ct
        from faster_whisper.feature_extractor import FeatureExtractor
        from scipy.signal import resample_poly
        from tokenizers import Tokenizer
        net = ct.models.Whisper(str(path), device='cpu', compute_type='int8', intra_threads=3)
        tokenizer = Tokenizer.from_file(str(path/'tokenizer.json'))
        prompt = [tokenizer.token_to_id('<|'+name+'|>') for name in
                  ('startoftranscript',self.lang,'transcribe','notimestamps')]
        features = FeatureExtractor()

        def recognize(clip):
            x = resample_poly(clip, 2, 3)
            # Keep at least one second of right context. Limit CPU use to one short window.
            frames = features(x, padding=max(16000, 80000-len(x)))
            encoded = net.encode(ct.StorageView.from_array(np.ascontiguousarray(frames[None,:,:])))
            out = net.generate(encoded, [prompt], beam_size=1, max_length=26,
                               return_scores=True, return_no_speech_prob=True)[0]
            return command(tokenizer.decode(out.sequences_ids[0]), out.scores[0], out.no_speech_prob)
        return recognize

    def start(self, blocks):
        if not self.model or self.busy or not 12 <= len(blocks) <= 98:
            return None
        self.busy = True
        return asyncio.create_task(self._predict(np.concatenate(blocks)))

    async def _predict(self, clip):
        try:
            return await asyncio.to_thread(self.model, clip)
        except Exception:
            self.disabled = True
            self.model = None
            _log.warning('Local command failed; falling back to lesson')
            return None
        finally:
            self.busy = False


def held_note(trace, target, previous=None):
    """Evaluate only an explicitly requested sustained note, never a free phrase."""
    if not isinstance(target, int) or not 36 <= target <= 84:
        return None
    path = np.asarray(trace['pitch'])
    valid = np.flatnonzero(path > 0)
    if len(valid) < 17 or len(valid) < .85*(valid[-1]-valid[0]+1):
        return None
    notes = path[valid[2:-2]]
    mid = np.median(notes)
    if np.quantile(abs(notes-mid), .9) > .70 or abs(mid-target) > 3:
        return None
    cents = int(round((mid-target)*100))
    span = max(4, len(notes)//4)
    drift = int(round(100*(np.median(notes[-span:])-np.median(notes[:span]))))
    if abs(cents) > 25:
        direction = 'suba' if cents < 0 else 'desça'
        if abs(cents) >= 75:
            text = 'Ficou abaixo. Ouça a nota e suba.' if cents < 0 else 'Ficou acima. Ouça a nota e desça.'
        else:
            text = 'Um pouco abaixo. Suba só um pouquinho.' if cents < 0 else 'Um pouco acima. Desça só um pouquinho.'
        if previous is not None and abs(previous)-abs(cents) >= 18:
            text = 'Mais perto. Agora '+direction+' um pouco.'
    elif abs(drift) >= 32:
        text = ('Caiu no final. Sustente a altura.' if drift < 0 else
                'Subiu no final. Mantenha a altura.')
    elif previous is not None and abs(previous) > 25:
        text = 'Agora chegou na nota. Repita assim.'
    else:
        text = 'No centro da nota. Repita na mesma altura.'
    return dict(text=text, cents=cents, drift=drift,
                label=f'Nota sustentada · {cents:+d} cents · variação final {drift:+d}')

def phrase_entry(trace, target, previous=None):
    """Compare the first stable attack to the exercise key, only in the requested drill."""
    if not isinstance(target, int) or not 36 <= target <= 84:
        return None
    path = np.asarray(trace['pitch'])
    voiced = np.flatnonzero(path > 0)
    if len(voiced)<20 or voiced[-1]-voiced[0] < 28:
        return None
    # Do not search the phrase for a note that agrees with the exercise.
    # Reject unstable starts, gaps and likely octave errors.
    start = voiced[0]
    first = path[start:start+4]
    if not np.all(first > 0) or np.ptp(first) > .8:
        return None
    center = float(np.median(first))
    cents = int(round(100*(center-target)))
    if abs(cents) > 150:
        return None
    notes = path[voiced]
    if (len(notes) < .55*(voiced[-1]-start+1)
            or np.count_nonzero(abs(notes-center) > 1) < 5
            or np.count_nonzero(abs(notes-center) < .9) < 6):
        return None
    if abs(cents) <= 30:
        text = ('Agora acertou a entrada. Mantenha essa altura.' if previous is not None and abs(previous)>30
                else 'A entrada ficou perto da nota. Repita sem mudar a altura inicial.')
    else:
        direction = 'suba' if cents < 0 else 'desça'
        if previous is not None and abs(previous)-abs(cents) >= 18:
            text = 'Chegou mais perto. Na primeira sílaba, '+direction+' mais um pouco.'
        else:
            text = ('Começou abaixo. Suba um pouco na primeira sílaba.' if cents < 0 else
                    'Começou acima. Desça um pouco na primeira sílaba.')
    return dict(text=text, cents=cents, label=f'Entrada · primeiros 160 ms · {cents:+d} cents')



def localize(cue, route, lang, previous):
    if lang == 'pt':
        return dict(text=cue['text'],label=cue['label'])
    cents=cue['cents']
    entry=route=='entry'
    label=('Entry' if entry else 'Held note')+f' · {cents:+d} cents'
    if abs(cents) > (30 if entry else 25):
        prefix='Closer. ' if previous is not None and abs(previous)-abs(cents)>=18 else ''
        text=prefix+('Aim a little higher' if cents<0 else 'Aim a little lower')
        text+=(' on the first syllable.' if entry else ' on the next note.')
    elif abs(cue.get('drift',0))>=32:
        text=('The end dipped.' if cue['drift']<0 else 'The end rose.')+' Keep the pitch steady.'
    else:
        text=('That entry was close to the key.' if entry else 'Right on pitch.')+' Repeat it once.'
    return dict(text=text,label=label)
