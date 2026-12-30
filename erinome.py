"""Pocket TTS Erinome. Stream the same 24 kHz model used in the audition. No model or input text is uploaded."""
import hashlib, urllib.request
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from settings import HOME

import onnxruntime as ort
from tokenizers import Tokenizer
from google.protobuf.internal.decoder import _DecodeVarint as varint

ORIGIN='https://huggingface.co/marcosremar2/pocket-tts-erinome-pt/resolve/ac153f972d18f60c4c13e445bc955ea66ea9eb94/onnx/'
HASH={
    'tokenizer.json':'b33e269f7f042a763080d71ba087d74d2f6759674b238a723c028e436b1a25ab',
    'voice.bin':'482d3c97ee187ccb60a23f3555b9a2d5562083926a0afed608b81b475e087213',
    'split/flow_lm.onnx':'4bf44f57bc359e7348fb6905d929c4b15673ae68daf523ca6a9244fadfeb9aae',
    'split/flow_lm.onnx.data':'2c2052fc21c7b572b21523d2dad9d5cb2c6a9dd73fa372dc59a509a87d381b6b',
    'split/mimi_decoder.onnx':'aa123848bd5cc930f0c1ca135667e2a8b085b39c86ed4cba4619d0c3319357d4',
    'split/mimi_decoder.onnx.data':'558e2432979a4eab555f086d70c609abf0efe96286d92549bc0d95bc562f6caa'}
def asset(key):
    file=HOME/'models'/'erinome'/key
    if file.is_file():
        data=file.read_bytes()
    else:
        with urllib.request.urlopen(ORIGIN+key, timeout=90) as f:
            data=f.read()
    if hashlib.sha256(data).hexdigest()!=HASH[key]:
        raise ValueError('Unexpected model data '+key)
    if not file.is_file():
        file.parent.mkdir(parents=True,exist_ok=True)
        file.write_bytes(data)
    return data


def fields(b):
    pos=0
    while pos<len(b):
        tag,pos=varint(b,pos)
        kind=tag&7
        if kind==0:
            data,pos=varint(b,pos)
        else:
            if kind==2:
                n,pos=varint(b,pos)
            else:
                n={1:8,5:4}[kind]
            data=b[pos:pos+n]
            pos+=n
        yield tag>>3,data


def network(part):
    # Load only external tensors from the pinned split models, from its verified cache.
    key='split/'+part+'.onnx'
    graph=asset(key)
    tensors=asset(key+'.data')
    names,values=[],[]
    for tag,obj in fields(dict(fields(graph))[7]):
        if tag!=5:continue
        props=list(fields(obj))
        meta=dict(props)
        if meta.get(14)!=1:continue
        ext=[dict(fields(v)) for k,v in props if k==13]
        where={pair[1]:pair[2] for pair in ext}
        dims=[v for k,v in props if k==1]
        dtype={1:np.float32,7:np.int64,6:np.int32,10:np.float16}[meta[2]]
        data=np.frombuffer(tensors,dtype=dtype,count=int(np.prod(dims)),offset=int(where[b'offset'])).reshape(dims)
        names.append(meta[8].decode())
        values.append(ort.OrtValue.ortvalue_from_numpy(data))
    opts=ort.SessionOptions()
    opts.intra_op_num_threads=3
    opts.inter_op_num_threads=1
    opts.enable_cpu_mem_arena=True
    opts.log_severity_level=3
    opts.add_session_config_entry('session.intra_op.allow_spinning','0')
    opts.add_session_config_entry('session.set_denormal_as_zero','1')
    opts.add_external_initializers(names,values)
    model=ort.InferenceSession(graph,sess_options=opts,providers=['CPUExecutionProvider'])
    return model


class Erinome:
    def __init__(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            jobs=[pool.submit(network,x) for x in ('flow_lm','mimi_decoder')]
            self.tok=Tokenizer.from_str(asset('tokenizer.json').decode())
            self.initial=np.frombuffer(asset('voice.bin'),'<f4').reshape(6,2,1,75,16,64)
            self.flow,self.decoder=[job.result() for job in jobs]

    def stream(self,text,seed=1234,step=4):
        """Decode Mimi incrementally, retaining its convolutional state across packets."""
        tok=np.array([self.tok.encode(text).ids],np.int64)
        rng=np.random.default_rng(seed)
        cache=self.initial
        state=np.zeros(526720,np.float32)
        offset=np.array([0],dtype=np.int64)
        pending=[]
        limit=min(300,25+len(text)*2)
        last=np.empty((1,0,32),np.float32)
        for i in range(-1,limit):
            inputs=dict(tokens=tok if i<0 else tok[:,:0],latent=last,
                        noise=rng.normal(0,.3**.5,(1,32)).astype('f'),cache=cache)
            lat,eos,cache=self.flow.run(None,inputs)
            if i<0:
                last=np.full((1,1,32),np.nan,np.float32)
                continue
            if i>=6 and eos.item()>-4:
                limit=min(limit,i+(5 if len(text.split())<=4 else 3))
            if i>=limit:break
            last=lat.reshape(1,1,32)
            pending.append(last)
            if len(pending)==step or i+1>=limit:
                audio,state=self.decoder.run(None,dict(latent=np.concatenate(pending,axis=1),state=state,offset=offset))
                offset+=16*len(pending)
                pending.clear()
                yield audio.ravel()
        if pending:
            audio,state=self.decoder.run(None,dict(latent=np.concatenate(pending,axis=1),state=state,offset=offset))
            yield audio.ravel()
