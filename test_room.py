"""Run in a fresh temporary profile. No browser mic, network downloads or real songs."""
import asyncio
import base64
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
from aiohttp.test_utils import TestClient, TestServer

import ear
import project
import quick
import server
from settings import HOST, PORT


def tone(hz,n):
    x = np.arange(ear.BLOCK*n)
    return (.08*np.sin(2*np.pi*hz*x/ear.RATE)).astype("<f4")


def prepare(root,lang,with_attempt):
    a,b = root/"First sample.wav",root/"Segunda voz.wav"
    a.write_bytes(ear.wav(tone(261.63,75)))
    b.write_bytes(ear.wav(tone(246.94,65)))
    summary=project.prepare(a,b if with_attempt else None,lang,"text","Practice")
    session=project.private_dir(summary["id"])
    assert session==project.private_dir()
    assert ("attempt" in summary)==with_attempt
    try:
        project.accept(session)
        raise AssertionError("An empty review should fail")
    except ValueError:
        pass
    draft=project.read(session/"draft.json")
    item=draft['lines'][0]
    assert abs(item["midi"]-60)<=1
    draft.update(review="Test review",goal="Steady pitch")
    item.update(text="One note",cue="Hold it",note="Listen",marks={"1":"hold"})
    project.write(session/"draft.json",draft)
    project.accept(session)
    data=project.lesson(session)
    assert abs(data['tracks']['reference']['duration']-3)<.01
    assert abs(len(project.decode(session/'reference.mp3'))/ear.RATE-3)<.2
    assert ("attempt" in data["tracks"])==with_attempt
    assert (item["attempt"] is not None)==with_attempt
    draft["lines"][0]["end"]=99
    try:
        project.validate(draft,data["tracks"])
        raise AssertionError("Bad range should fail")
    except ValueError:
        pass
    return session,data


async def integration(folder,data):
    r=server.Room(folder,data)
    url=f"http://{HOST}:{PORT}"
    front={"Host":f"{HOST}:{PORT}"}
    private={"Host":f"{HOST}:{PORT+1}","X-Lesson":"control"}
    async with TestClient(TestServer(server.application(r))) as browser, TestClient(TestServer(server.application(r,True))) as agent:
        async def command(op,**args):
            res=await agent.post('/control',json={"op":op,**args},headers=private)
            assert res.status==200
            return await res.json()
        async def open_mic(mode):
            ws=await browser.ws_connect('/live/'+data['id'],headers=front,origin=url)
            assert (await ws.receive_json())['kind']=='status'
            await ws.send_str(mode)
            assert (await ws.receive_json())['kind']=='live'
            return ws
        for asset in ('','room.js','mic.js','style.css','locale.js','lesson','piano/60','media/reference'):
            res=await browser.get('/'+asset,headers=front)
            assert res.status==200,(asset,res.status)
            assert await res.read()
        for path in ('/control','/server.py','/draft.json','/.git/config','/media/missing'):
            assert (await browser.get(path,headers=front)).status==404
        assert (await browser.get('/lesson',headers={'Host':'example.org'})).status==403
        assert (await agent.post('/control',json={},headers={**private,'Origin':url})).status==403
        assert (await browser.get('/media/attempt',headers=front)).status==(200 if 'attempt' in data['tracks'] else 404)
        async def capture(ws):
            for frame in np.concatenate([np.zeros(ear.BLOCK*35),tone(261.63,30),np.zeros(ear.BLOCK*40)]).astype('<f4').reshape(-1,ear.BLOCK):
                await ws.send_bytes(frame.tobytes())
                m=await ws.receive_json()
                if m['kind']=='heard':
                    return m
                assert m['kind']=='level'
            raise AssertionError('No segment')
        ws=await open_mic('practice')
        await ws.send_str('speed:note:60')
        m=await capture(ws)
        assert m['route']=='note'
        comment=await ws.receive_json()
        assert ('Right on pitch' if data['lang']=='en' else 'No centro') in comment['text']
        assert (await command('listen'))['event']=='practice'
        assert not r.events and not r.metrics
        await ws.send_str("stop")
        await ws.close()
        assert not r.history
        await command('ready')
        ws=await open_mic("start")
        assert (await command('listen'))['event']=='start'
        await ws.send_str('speed:fast:60')
        await ws.send_str('board:'+json.dumps({"index":0,"midi":60}))
        m=await capture(ws)
        assert (await ws.receive_json())["kind"]=="level"
        heard=await command('listen',timeout=1)
        assert len(base64.b64decode(heard['audio']))>1000
        assert heard['board']['midi']==60 and heard['num']==m['num']
        n=m['num']
        await command('reply',num=n,board={"index":0,"take":True,"marks":{"0":"up"}},text="Lift",play={"midi":60},turnMs=0)
        feedback=await ws.receive_json()
        assert feedback['play']['midi']==60 and feedback['board']['marks']['0']=='up'
        await ws.send_str("metric:"+json.dumps(dict(num=n,pause=720,teacher=100,voice=200,total=1020)))
        await ws.send_str("play:"+str(n))
        assert (await ws.receive_bytes()).startswith(b"RIFF")
        await ws.send_str(f"save:{n}:0")
        item=(await ws.receive_json())["item"]
        assert (await browser.get("/media/"+item["key"],headers=front)).status==200
        assert (await command("metrics"))["rows"][-1]["total"]==1020
        await ws.send_str("pause")
        await ws.close()
        assert (await command('listen',timeout=1))['event']=='pause'
        assert not r.history and not r.alive
        await command("away")
        await command("end")
        await command("ready")
        assert (await command("listen",timeout=.01))["event"]=="idle"
        await command("away")
        print(data["lang"],"passed import, review, privacy, playback, local and guided coaching, save, timing and shutdown")


def main():
    assert quick.command("Play the original.",-.3,.1)=="original"
    assert quick.command("Me dá a nota.",-.2,.1)=="note"
    assert quick.command("Don't play the original.",-.2,.1) is None
    gate=ear.Ears()
    gate.quick=True
    samples=np.concatenate([tone(261.63,25),np.zeros(ear.BLOCK*15),tone(261.63,25),np.zeros(ear.BLOCK*30)])
    assert sum(gate.feed(f)[1] is not None for f in samples.reshape(-1,ear.BLOCK))==1
    with TemporaryDirectory(prefix="canto-check-") as d, patch.object(project,"HOME",Path(d)), patch.object(quick.Commands,"warm",lambda self:None):
        for lang,take in [("en",True),("pt",False)]:
            case=prepare(Path(d),lang,take)
            asyncio.run(asyncio.wait_for(integration(*case),20))


if __name__=="__main__":
    main()
