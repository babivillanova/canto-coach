"""Single-student, loopback-only lesson. Only takes explicitly saved by the student go to disk."""
import asyncio
import base64
import json
import time
import subprocess
from collections import deque
from pathlib import Path

from aiohttp import web, WSMsgType
import numpy as np
import webbrowser
import voices
from settings import HOST, PORT
import archive
import quick
from ear import Ears, BLOCK, RATE, describe, mp3, wav

HERE = Path(__file__).parent
clock = time.monotonic


class Room:
    def __init__(self, root, data):
        self.root = root
        self.data = data
        self.lang = data['lang']
        self.takes = root/'takes'
        self.voice = data['voice']
        self.voice_status = 'ready' if self.voice in ('system','text') else 'loading'
        self.speaker = asyncio.Lock()
        self.ws = None
        self.practice = False
        self.focus = data['plan']['focus']
        self.scope = 'line'
        self.selections = {}
        self.board = None
        self.pinned = {}
        self.touch = 0
        self.events = deque()
        self.ready = asyncio.Event()
        self.history = {}
        self.alive = False
        self.n = 0
        self.epoch = 0
        self.seen = 0
        self.sound = 0
        self.waiting = False
        self.commands = quick.Commands(self.lang)
        self.speed = 'full'
        self.target = 60
        self.last_note = None
        self.turns = {}
        self.metrics = deque(maxlen=100)
        self.since = None
        self.maxdb = -99

    def online(self):
        return self.touch > 0 and clock()-self.touch < 75

    def reset(self):
        self.epoch += 1
        self.events.clear()
        self.history.clear()
        self.speed = 'full'
        self.last_note = None
        self.turns.clear()
        self.pinned.clear()
        self.selections.clear()
        self.scope='line'
        self.board = None
        self.practice = False
        self.alive = False
        self.since = None
        self.maxdb = -99
        self.sound = 0

    def signal(self, name, **data):
        self.events.append(dict(event=name, **data))
        self.ready.set()

    async def send(self, **data):
        if self.ws is not None and not self.ws.closed:
            await self.ws.send_json(data)

    def info(self):
        return dict(online=self.online(),connected=bool(self.ws is not None and not self.ws.closed),
                    live=self.alive,practice=self.practice,index=self.focus,scope=self.scope,pending=len(self.events),count=self.n,
                    speed=self.speed,commands=bool(self.commands.model),language=self.lang,session=self.data["id"],peak=self.maxdb,voice=self.sound,board=self.board if self.alive and not self.practice else None)

    def feedback_stats(self, data):
        turn = self.turns.get(data.get('num'))
        if not turn or 'sent' not in turn:
            return {}
        # The controller measures its own interval. Never subtract clocks across hosts.
        elapsed = round(1000*(clock()-turn['sent']))
        model = data.get('turnMs')
        stats = dict(queue=turn['queue'], prepare=turn['prepare'], roundtrip=elapsed)
        if isinstance(model,int) and 0 <= model <= elapsed+2:
            stats.update(turn=model, bridge=max(0,elapsed-model))
        return stats

    def metric(self, payload):
        if self.practice or not self.alive or len(payload)>500:
            return
        try:
            row=json.loads(payload)
            if not isinstance(row,dict) or not isinstance(row.get('num'),int):
                return
            turn=self.turns.get(row['num'])
            if turn is None or turn.get('logged'):
                return
            times={k:row[k] for k in ('pause','teacher','voice','total')}
            if not all(isinstance(v,int) and 0<=v<=180000 for v in times.values()):
                return
            turn['logged']=True
            self.metrics.append(dict(session=self.epoch,num=row['num'],route=turn['route'],
                                     **times,**turn.get('stats',{})))
        except (KeyError,ValueError,RecursionError):
            pass

    def new_clip(self,a,route='teacher'):
        self.n += 1
        self.history[self.n]=a
        self.selections[self.n]=(self.focus,self.scope)
        self.turns[self.n] = dict(start=clock(),route=route)
        if not self.practice and route=='teacher':
            self.signal('audio',num=self.n,index=self.focus,seconds=round(len(a)/RATE,2))
        while len(self.history)>18:
            oldest=min(self.history)
            self.turns.pop(oldest,None)
            self.pinned.pop(oldest,None)
            self.selections.pop(oldest,None)
            del self.history[oldest]


async def student(request):
    r=request.app['room']
    if request.headers.get('Origin') != f'http://{HOST}:{PORT}' or request.match_info["sid"] != r.data["id"]:
        raise web.HTTPForbidden()
    ws=web.WebSocketResponse(heartbeat=14,max_msg_size=32768)
    await ws.prepare(request)
    previous=r.ws
    if previous is not None and not previous.closed and r.alive:
        await ws.send_json(dict(kind="busy"))
        await ws.close()
        return ws
    r.ws=ws
    # Only a microphone session owns the room. An idle legacy tab may be
    # watching status but must not prevent a student from starting elsewhere.
    if previous is not None and not previous.closed:
        try:
            await previous.send_json(dict(kind='busy'))
            await previous.close()
        except ConnectionError:
            pass
    ear=Ears()
    r.seen=clock()
    await ws.send_json(dict(kind="status",online=r.online()))
    try:
        async for msg in ws:
            if r.ws is not ws:
                break
            r.seen=clock()
            if msg.type==WSMsgType.TEXT:
                op=msg.data
                if op in ('start','calibrate','practice') and not r.alive:
                    if op!='practice' and not r.online():
                        await ws.send_json(dict(kind='stop',reason='Coach offline.' if r.lang=='en' else 'A aula ainda não está conectada.'))
                        continue
                    r.reset()
                    r.practice=op=='practice'
                    r.alive=True
                    r.since=clock()
                    ear=Ears(calibrate=(op!='start'))
                    if not r.practice:
                        r.signal('start')
                    await ws.send_json(dict(kind='live',practice=r.practice))
                elif op in ('stop','pause'):
                    inform=r.alive and not r.practice
                    r.reset()
                    ear=Ears()
                    if inform:
                        r.signal(op)
                elif op.startswith('focus:') and op[6:].isdigit():
                    if len(op)<11 and 0<=int(op[6:])<len(r.data['plan']['lines']):
                        if r.focus!=int(op[6:]):
                            r.last_note=None
                            ear.clear()
                        r.focus=int(op[6:])
                elif op.startswith('metric:'):
                    r.metric(op[7:])
                elif op.startswith('speed:') and r.alive:
                    fields=op.split(':')
                    if (len(fields)==3 and fields[1] in ('fast','full','note','entry')
                            and len(fields[2])==2 and fields[2].isdigit() and 36<=int(fields[2])<=84):
                        if (r.speed,r.target)!=(fields[1],int(fields[2])):
                            ear.clear()
                            r.last_note=None
                        r.speed,r.target=fields[1],int(fields[2])
                        ear.quick=r.speed in ('note','entry') or (r.speed=='fast' and not r.practice)
                        if r.speed=='fast' and not r.practice:
                            r.commands.warm()
                elif op in ('scope:line','scope:verse','scope:all') and r.alive:
                    scope=op[6:]
                    if r.scope!=scope:
                        r.last_note=None
                        ear.clear()
                    r.scope=scope
                    ear.max_blocks={'line':500,'verse':1000,'all':2250}[scope] if r.practice else 500
                    ear.pause_blocks={'line':28,'verse':40,'all':54}[scope]
                elif op.startswith('board:') and r.alive and not r.practice and len(op)<3000:
                    try:
                        view=json.loads(op[6:])
                        if isinstance(view,dict):
                            r.board=view
                    except (ValueError,RecursionError):
                        pass
                elif op.startswith('save:') and r.alive:
                    fields=op.split(':')
                    if len(fields)!=3 or not all(f.isdigit() for f in fields[1:]):
                        continue
                    num,index=map(int,fields[1:])
                    a=r.history.get(num)
                    epoch=r.epoch
                    try:
                        if a is None:
                            raise ValueError('Expired')
                        if num not in r.pinned:
                            focus,scope=r.selections[num]
                            item=await asyncio.to_thread(archive.save,a,focus,scope,r.takes)
                            if r.epoch!=epoch:
                                continue
                            r.pinned[num]=item
                        await ws.send_json(dict(kind='saved',num=num,item=r.pinned[num]))
                    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):
                        await ws.send_json(dict(kind='saveError',num=num))
                elif op=='clear':
                    ear.clear()
                elif op in ('near','soft','focus'):
                    ear.mode=op
                    ear.clear()
                elif op.startswith('play:') and r.alive and op[5:].isdigit():
                    key=int(op[5:])
                    if key in r.history:
                        await ws.send_bytes(wav(r.history[key]))
                elif op=='ping':
                    await ws.send_json(dict(kind="status",online=r.online()))
            elif msg.type==WSMsgType.BINARY and r.alive and len(msg.data)==BLOCK*4:
                x=np.frombuffer(msg.data,dtype='<f4')
                if not np.isfinite(x).all():
                    continue
                pending=ear.pending
                level,clip=ear.feed(x)
                if (ear.quiet==5 and r.speed=='fast' and not r.practice and r.scope=='line'
                        and ear.mode!='soft'):
                    # A new voiced frame or a reset invalidates this prediction.
                    ear.pending=r.commands.start(ear.blocks)
                r.maxdb=max(r.maxdb,level['db'])
                if level['active']:
                    r.sound += 1
                await ws.send_json(level)
                if clip is not None:
                    if len(r.events)>=5:
                        await shut(r,"Paused to catch up on feedback." if r.lang=="en" else "Pausa para atualizar os comentários.")
                        continue
                    trace=archive.trace(clip)
                    result=None
                    route='teacher'
                    if r.speed in ('note','entry') and r.scope=='line':
                        analyze=quick.held_note if r.speed=='note' else quick.phrase_entry
                        cue=analyze(trace,r.target,r.last_note)
                        if cue:
                            route=r.speed
                            result=quick.localize(cue,route,r.lang,r.last_note)
                            r.last_note=cue['cents']
                    elif (r.speed=='fast' and not r.practice and pending and pending.done()
                          and len(clip)<ear.max_blocks*BLOCK and not pending.cancelled()):
                        command=pending.result()
                        if command:
                            route='command'
                            play=dict(midi=r.target) if command=='note' else dict(track='reference',index=r.focus)
                            result=dict(play=play)
                    r.new_clip(clip,route)
                    await ws.send_json(dict(kind='heard',num=r.n,index=r.focus,scope=r.scope,
                                            oldest=min(r.history),trace=trace,route=route))
                    if result:
                        await ws.send_json(dict(kind='feedback',num=r.n,route=route,**result))
            elif msg.type == WSMsgType.ERROR:
                break
    finally:
        if r.ws is ws:
            was_live=r.alive and not r.practice
            r.ws=None
            if r.alive:
                r.reset()
            if was_live:
                r.signal('closed')
    return ws


async def shut(r,reason):
    inform=not r.practice
    r.reset()
    if inform:
        r.signal('stop')
    await r.send(kind="stop",reason=reason)


async def guard(r):
    while True:
        await asyncio.sleep(1)
        if r.alive and ((not r.practice and not r.online()) or clock()-r.seen>12 or clock()-r.since>1800):
            await shut(r,'Session paused. Microphone off.' if r.lang=='en' else 'Sessão pausada. Microfone desligado.')


async def teacher(request):
    # Only local, non-browser clients may access the instructor endpoint.
    if request.headers.get('Origin') or request.headers.get('X-Lesson')!='control':
        raise web.HTTPForbidden()
    r=request.app['room']
    data=await request.json()
    if not isinstance(data,dict) or not isinstance(data.get("text",""),str) or len(data.get("text",""))>600:
        raise web.HTTPBadRequest()
    if "num" in data and type(data["num"]) is not int:
        raise web.HTTPBadRequest()
    op=data.get("op","state")
    if op=='state':
        return web.json_response(r.info())
    if op=='metrics':
        return web.json_response(dict(rows=list(r.metrics)))
    if op not in ('ready','away','listen','reply','end'):
        raise web.HTTPBadRequest()
    if r.practice and op not in ('ready','away'):
        return web.json_response(dict(event='practice',**r.info()))
    if op=='end':
        r.touch=0
        await shut(r,data.get('text','Lesson ended.' if r.lang=='en' else 'Aula encerrada.'))
        await r.send(kind='status',online=False)
        return web.json_response(r.info())
    if op=='away' and (not r.alive or r.practice):
        r.touch=0
        await r.send(kind='status',online=False)
        return web.json_response(r.info())
    if op=='away':
        return web.json_response(dict(event='live', **r.info()))
    if op=='ready' and not r.alive and not r.waiting:
        # A new coach must not inherit the previous student's terminal event.
        r.events.clear()
        r.ready.clear()
    before=r.online()
    r.touch=clock()
    if not before:
        if op=='ready' and not r.practice:
            r.commands.warm()
        await r.send(kind="status",online=True)
    board=data.get('board')
    if data.get('text') or data.get('play') or board:
        if r.alive and not r.practice and (not data.get('num') or data['num'] in r.history):
            stats=r.feedback_stats(data)
            if stats:
                r.turns[data['num']]['stats']=stats
            await r.send(kind='feedback',route='teacher',stats=stats,board=board,text=data.get('text',''),play=data.get('play'),
                         label=data.get('label',''),num=data.get('num'),compare=data.get('compare'))
        else:
            return web.json_response(dict(event='inactive',**r.info()))
    if op!='listen':
        return web.json_response(r.info())
    if r.waiting:
        raise web.HTTPConflict()
    r.waiting=True
    try:
        if not r.events:
            r.ready.clear()
            try:
                await asyncio.wait_for(r.ready.wait(), min(24,float(data.get('timeout',22))))
            except asyncio.TimeoutError:
                pass
        r.touch=clock()
        if not r.events:
            return web.json_response(dict(event='idle',**r.info()))
        result=r.events.popleft()
        if result.get('event')=='audio':
            i=result['num']
            epoch=r.epoch
            a=r.history.get(i)
            if a is None:
                return web.json_response(dict(event='discarded'))
            turn=r.turns[i]
            started=clock()
            turn['queue']=round(1000*(started-turn['start']))
            b=await asyncio.to_thread(mp3,a)
            if not r.alive or r.epoch!=epoch:
                return web.json_response(dict(event='discarded'))
            result.update(audio=base64.b64encode(b).decode(),track=describe(a))
            turn['sent']=clock()
            turn['prepare']=round(1000*(turn['sent']-started))
        result.update(r.info())
        return web.json_response(result)
    finally:
        r.waiting=False


async def warm(r):
    if r.voice_status == "ready":
        return
    try:
        await asyncio.to_thread(voices.model, r.voice)
        r.voice_status = "ready"
    except Exception as exc:
        r.voice_status = "failed"
        print("Voice unavailable. Use system voice or captions.",type(exc).__name__,flush=True)


async def speak(request):
    r=request.app["room"]
    if request.headers.get("Origin")!=f"http://{HOST}:{PORT}":
        raise web.HTTPForbidden()
    if r.voice_status!="ready" or r.voice in ("system","text"):
        raise web.HTTPServiceUnavailable()
    if request.content_type!="application/json":
        raise web.HTTPBadRequest()
    text=(await request.json()).get("text")
    if not isinstance(text,str) or not 0<len(text.strip())<=600:
        raise web.HTTPBadRequest()
    async with r.speaker:
        stream=voices.stream(r.voice,text)
        response=web.StreamResponse(headers={"Content-Type":"application/octet-stream","Cache-Control":"no-store"})
        await response.prepare(request)
        try:
            while request.transport and not request.transport.is_closing():
                data=await asyncio.to_thread(next,stream,None)
                if data is None:
                    break
                await response.write(np.clip(data,-1,1).astype("<f4").tobytes())
            await response.write_eof()
        except (ConnectionResetError,BrokenPipeError):
            pass
        return response


async def page(request):
    name=request.match_info.get("file") or "index.html"
    if name not in {"index.html","room.js","locale.js","style.css","mic.js"}:
        raise web.HTTPNotFound()
    return web.FileResponse(HERE/"web"/name)


async def status(request):
    r=request.app["room"]
    return web.json_response(dict(online=r.online(),occupied=r.alive,voice=r.voice_status,
                                  commands=bool(r.commands.model),id=r.data["id"]))


async def info(request):
    r=request.app["room"]
    return web.json_response(dict(**r.data,takes=await asyncio.to_thread(archive.recordings,r.takes)))


async def media(request):
    r=request.app["room"]
    key=request.match_info["key"]
    if key in r.data["tracks"]:
        folder=r.root
    elif archive.VALID.fullmatch(key):
        folder=r.takes
    else:
        raise web.HTTPNotFound()
    return web.FileResponse(folder/(key+".mp3"),headers={"Content-Type":"audio/mpeg"})


async def piano(request):
    midi=request.match_info["midi"]
    if not midi.isdigit() or len(midi)!=2 or not 36<=int(midi)<=95:
        raise web.HTTPNotFound()
    return web.Response(body=await asyncio.to_thread(archive.piano_note,int(midi)),content_type="audio/wav")


@web.middleware
async def local(request,handler):
    if request.host != f'{HOST}:{request.app["port"]}':
        raise web.HTTPForbidden()
    if (request.headers.get("Sec-Fetch-Site","none") not in ("none","same-origin")
            and not (request.path=="/" and request.method=="GET")):
        raise web.HTTPForbidden()
    response=await handler(request)
    if not response.prepared:
        response.headers.update({"Cache-Control":"no-store","Referrer-Policy":"no-referrer",
            "X-Content-Type-Options":"nosniff","Cross-Origin-Resource-Policy":"same-origin",
            "Content-Security-Policy":f"default-src 'self'; media-src 'self' blob:; connect-src 'self' ws://{HOST}:{PORT}; frame-ancestors 'none'; object-src 'none'; base-uri 'none'",
            "Permissions-Policy":"microphone=(self),camera=()"})
    return response


def application(r, control=False):
    app=web.Application(middlewares=[local],client_max_size=32000)
    app["room"]=r
    app["port"]=PORT+int(control)
    if control:
        app.router.add_post("/control",teacher)
    else:
        app.router.add_get("/live/{sid}",student)
        app.router.add_get("/room",status)
        app.router.add_get("/lesson",info)
        app.router.add_get("/media/{key}",media)
        app.router.add_get("/piano/{midi}",piano)
        app.router.add_post("/speak",speak)
        app.router.add_get("/{file:.*}",page)
    return app


async def main(root,data,open_tab):
    room=Room(root,data)
    runners=[]
    try:
        for ctl in (False,True):
            app=application(room,ctl)
            runner=web.AppRunner(app,access_log=None)
            await runner.setup()
            runners.append(runner)
            await web.TCPSite(runner,HOST,app["port"]).start()
        url=f"http://{HOST}:{PORT}/"
        print("Canto",url,"session",data["id"],flush=True)
        preload=asyncio.create_task(warm(room))
        if open_tab:
            await asyncio.to_thread(webbrowser.open,url)
        await guard(room)
    finally:
        for runner in runners:
            await runner.cleanup()
