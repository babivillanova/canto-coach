import {language} from './locale.js'
const $=id=>document.getElementById(id)
const make=(tag,cls='',text='')=>{const n=document.createElement(tag);n.className=cls;n.textContent=text;return n}
function button(label,click,cls=''){const b=make('button',cls,label);b.onclick=click;return b}
function get(key,fallback){try{return JSON.parse(localStorage.getItem(key))??fallback}catch{return fallback}}
function save(key,value){try{localStorage.setItem(key,JSON.stringify(value))}catch{}}
function warn(s=''){$('error').hidden=!s;$('error').textContent=s}
function status(s){$('status').textContent=s}
const clamp=(x,a,b)=>Math.max(a,Math.min(b,x))
const clock=s=>[Math.floor(s/60),Math.floor(s%60)].map(v=>String(v).padStart(2,'0')).join(':')
const pad=n=>String(n).padStart(2,'0')
const noteName=n=>(en?'C C♯ D D♯ E F F♯ G G♯ A A♯ B':'Dó Dó♯ Ré Ré♯ Mi Fá Fá♯ Sol Sol♯ Lá Lá♯ Si').split(' ')[(n+120)%12]+(Math.floor(n/12)-1)
let room,t,en,key,lines,index,tool='',history=[],undos=[],saved=[],picked='',recent=[],current=[],targetOct=48
let online=false,busy=false,live=false,loading=false,solo=false,session=0,started=0
let stream,ctx,node,src,ws,lastMessage,serverVoice,commands=false
let playing=false,action=0,player,controller,sources=[],waiting,delayed,liveVoice=0
const pending=new Map(), post=data=>{if(ws?.readyState===1)ws.send(data)}
const scope=()=>$('scope').value
const line=()=>lines[index]
const route=r=>r==='entry'?t.entry:r==='note'?t.note:r==='command'?t.command:t.teacher

function board(){
  const begin=Math.floor(index/4)*4
  $('page').textContent=(begin/4+1)+' / '+Math.ceil(lines.length/4)
  $('prev').disabled=!begin;$('next').disabled=begin+4>=lines.length
  $('lines').replaceChildren()
  lines.slice(begin,begin+4).forEach((l,j)=>{
    const i=begin+j,row=make('div','row'+(i===index?' selected':''))
    const num=button(pad(i+1),()=>{focus(i);play('A',0,false)})
    num.title=t.a+' '+(i+1)
    const body=make('div')
    l.text.trim().split(/\s+/).forEach((word,k)=>{
      const mark=l.marks?.[k]||''
      const b=button(word,()=>{
        if(!tool){focus(i);return}
        const marks={...l.marks}
        if(tool==='erase'||marks[k]===tool)delete marks[k];else marks[k]=tool
        change(i,{marks})
      },'word '+mark)
      b.title=mark?t[mark]:t.phrase+' '+(i+1)
      body.append(b,' ')
    })
    if(l.note)body.append(make('div','scribble',l.note))
    const edit=button('✎',()=>{focus(i);$('lyric').value=l.text;$('noteText').value=l.note||'';$('cue').value=l.cue||'';$('midi').value=l.midi;$('editor').showModal()},'pen')
    edit.title=t.edit;edit.setAttribute('aria-label',t.edit+' '+(i+1))
    row.append(num,body,edit);$('lines').append(row)
  })
  $('tools').replaceChildren()
  for(const id of ['strong','soft','hold','up','down','breath','erase']){
    const b=button(t[id],()=>{tool=tool===id?'':id;board()})
    b.setAttribute('aria-pressed',tool===id);$('tools').append(b)
  }
  const undo=button('↶ '+t.undo,()=>{const [i,l]=undos.pop();lines[i]=l;persist();focus(i)})
  undo.disabled=!undos.length;$('tools').append(undo)
}
function persist(){save(key+'edit',{version:room.plan,lines})}
function change(i,patch){
  undos.push([i,lines[i]])
  if(undos.length>80)undos.shift()
  lines[i]={...lines[i],...patch}
  persist();focus(i)
}
function sync(){
  if(!live)return
  post('focus:'+index);post('scope:'+scope());post('speed:'+$('mode').value+':'+line().midi)
  if(!solo)post('board:'+JSON.stringify({...line(),index,scope:scope()}))
}
function focus(i){
  if(!Number.isInteger(i)||!lines[i])return
  if(playing)silence()
  if(index!==i){picked='';current=[];liveVoice=0}
  index=i
  $('advice').textContent=history.find(h=>h.index===i)?.text||line().cue||room.plan.goal
  board();tracks();sync()
  targetOct=clamp(12*Math.floor((line().midi-6)/12),36,60)
  keys()
}
function selected(){
  const a=room.tracks.reference
  const range=scope()==='all'?[0,a.duration]:[line().start,line().end]
  const b=room.tracks.attempt
  const cut=b&&(scope()==='all'?[0,b.duration]:line().attempt)
  const list=[...recent.filter(r=>!r.unclassified),...saved].filter(r=>r.scope===scope()&&(r.scope==='all'||r.index===index))
    .map(r=>({...r,window:[0,r.duration]}))
  if(cut)list.push({...b,key:'attempt',name:t.first,window:cut})
  return {A:{...a,key:'reference',window:range},B:list.find(r=>r.key===picked)||list[0],list}
}
function tracks(){
  const {A,B,list}=selected()
  $('take').replaceChildren(...list.map(x=>new Option(x.name,x.key)))
  if(!B)$('take').add(new Option(t.none,''))
  $('take').disabled=$('b').disabled=$('both').disabled=!B
  $('save').hidden=!B?.num
  $('take').value=B?.key||''
  $('timeA').textContent=clock(A.window[0])+' – '+clock(A.window[1])
  $('you').textContent=current.length?t.you:B?.name||t.you
  wave('A',A);wave('B',B);drawPitch()
}
function canvas(id){
  const c=$(id),s=devicePixelRatio||1,w=c.clientWidth,h=c.clientHeight
  if(c.width!==Math.round(w*s)||c.height!==Math.round(h*s)){c.width=w*s;c.height=h*s}
  const g=c.getContext('2d');g.setTransform(s,0,0,s,0,0);g.clearRect(0,0,w,h)
  return {g,w,h}
}
function portion(item,field){
  return item?item[field].slice(Math.floor(item.window[0]/item.hop),Math.ceil(item.window[1]/item.hop)):[]
}
function wave(side,item){
  const {g,w,h}=canvas('wave'+side),v=portion(item,'wave')
  for(let x=0;x<w;x+=3){
    const i=Math.floor(x/w*v.length),n=Math.max(1,...v.slice(i,Math.ceil((x+3)/w*v.length)))*.38
    g.fillStyle=!item?'#e0dfeb':side==='A'?'#8162c8':'#249b90'
    g.fillRect(x,(h-n)/2,2,n)
  }
}
function align(values){
  const pos=values.findIndex((v,i)=>v>0&&values[i+1]>0)
  return pos>0?values.slice(pos):values
}
let hoverNotes=[]
function drawPitch(){
  const {A,B}=selected(),a=align(portion(A,'pitch')),b=align(current.length?current:portion(B,'pitch'))
  const pitches=[...a,...b,line().midi].filter(n=>n>0).sort((v,u)=>v-u)
  const lo=Math.min(line().midi-4,Math.floor(pitches[Math.floor(pitches.length*.04)])-2)
  const hi=Math.max(line().midi+4,Math.ceil(pitches[Math.floor(pitches.length*.96)])+2)
  // E/F and B/C are one semitone apart. Reserve a row for every visible natural.
  const height=Math.max(255,(hi-lo)*14+24)+'px'
  if($('pitch').style.height!==height)$('pitch').style.height=height
  const {g,w,h}=canvas('pitch')
  const y=n=>10+(hi-n)/(hi-lo)*(h-22)
  const span=Math.max(1,a.length,b.length),x=i=>42+i*(w-46)/span
  g.font='12px system-ui';g.lineWidth=1
  hoverNotes=[]
  for(let n=lo;n<=hi;n++){
    if(n!==line().midi&&noteName(n).includes('♯'))continue
    const pos=y(n),target=n===line().midi
    g.strokeStyle=target?'#c5b2ee':'#eeeaf3';g.beginPath();g.moveTo(40,pos);g.lineTo(w,pos);g.stroke()
    g.fillStyle=target?'#6844be':'#656177';g.fillText(noteName(n),0,pos+4);hoverNotes.push([pos,n])
  }
  $('pitch').setAttribute('aria-label',t.pitch+' · '+hoverNotes.map(p=>noteName(p[1])).join(', '))
  for(const [seq,color] of [[a,'#7754c4'],[b,'#138877']]){
    g.beginPath();g.lineWidth=2.3;g.strokeStyle=color;g.lineCap='round'
    let last=0
    seq.forEach((n,i)=>{
      if(n>=lo&&n<=hi){
        if(last&&Math.abs(last-n)<5)g.lineTo(x(i),y(n))
        else g.moveTo(x(i),y(n))
        last=n
      }else last=0
    })
    g.stroke()
  }
}
function keys(){
  $('keys').replaceChildren()
  for(let i=targetOct;i<=targetOct+24;i++){
    const name=noteName(i),black=name.includes('♯')
    const b=button(black?'':name,()=>piano([i]),'key'+(black?' black':'')+(line().midi===i?' target':''))
    b.title=name;b.dataset.key=i;b.setAttribute('aria-label',name);$('keys').append(b)
  }
  $('down').disabled=targetOct<=36;$('up').disabled=targetOct>=60
  $('range').textContent=noteName(targetOct)+' – '+noteName(targetOct+24)
  $('tonic').textContent=t.tonic+' · '+noteName(line().midi)
}
function silence(){
  ++action;clearTimeout(delayed);waiting=null;playing=false
  controller?.abort();controller=null
  if(player){player.onended=player.onerror=player.onplaying=null;player.pause();if(player.src.startsWith('blob:'))URL.revokeObjectURL(player.src);player=null}
  for(const s of sources){s.onended=null;try{s.stop()}catch{}s.disconnect()}
  sources=[]
  if(window.speechSynthesis?.speaking||window.speechSynthesis?.pending)speechSynthesis.cancel()
  $('silence').hidden=true
  for(const b of document.querySelectorAll('.lit'))b.classList.remove('lit')
  status(live?t.idle:t.off)
}
function output(){
  silence();warn();playing=true;post('clear');liveVoice=0;current=[];$('pitchLabel').textContent=''
  $('silence').hidden=false;status(t.playback)
  return action
}
function done(id,next){
  if(id!==action)return
  clearTimeout(delayed)
  delayed=setTimeout(()=>{if(id===action){silence();next?.()}},180)
}
function play(side,offset=0,loop=true,after=null,sound=null,custom=null){
  const item=custom||selected()[side]
  if(!item)return
  const id=output()
  const [start,end]=item.window
  const fail=()=>{if(id===action){silence();warn(t.noAudio)}}
  function load(url){
    if(id!==action)return
    const a=player=new Audio()
    a.onerror=fail
    a.onloadedmetadata=()=>{
      if(id!==action)return
      a.currentTime=start+offset*(end-start);a.playbackRate=+$('rate').value
      a.play().catch(fail)
    }
    const finish=()=>{if(id===action){a.pause();done(id,after||(loop&&$('loop').checked?()=>play(side):null))}}
    a.onplaying=()=>{
      if(id!==action)return
      sound?.();sound=null
      clearTimeout(delayed)
      delayed=setTimeout(finish,Math.max(0,(end-a.currentTime)*1000/a.playbackRate))
    }
    a.onended=finish;a.src=url
  }
  delayed=setTimeout(fail,9000)
  if(item.num){waiting=blob=>load(URL.createObjectURL(blob));post('play:'+item.num)}
  else load('/media/'+item.key)
}
function pair(){play('A',0,false,()=>play('B',0,false,()=>$('loop').checked&&pair()))}
function piano(seq,sound){
  const notes=seq.filter(n=>Number.isInteger(n)&&n>=36&&n<=95).slice(0,12)
  if(!notes.length)return
  const id=output()
  function strike(){
    if(id!==action)return
    player?.pause()
    const n=notes.shift()
    for(const b of $('keys').children)b.classList.toggle('lit',+b.dataset.key===n)
    const a=player=new Audio('/piano/'+n)
    a.onplaying=()=>{if(id===action){sound?.();sound=null;clearTimeout(delayed);delayed=setTimeout(()=>notes.length?strike():done(id),notes.length?540:1200)}}
    a.onerror=()=>{if(id===action){silence();warn(t.noAudio)}}
    delayed=setTimeout(a.onerror,5000)
    a.play().catch(a.onerror)
  }
  strike()
}
let system=[],standalone,lastVoiceChoice
function fillVoices(){
  const list=$('voice'),selected=lastVoiceChoice||room.voice
  system=(window.speechSynthesis?.getVoices()||[]).filter(v=>v.localService&&v.lang.toLowerCase().startsWith(room.lang))
  const options=system.map(v=>new Option(v.name+' · '+v.lang,'os:'+v.voiceURI))
  if(!['system','text'].includes(room.voice))options.unshift(new Option(room.voice+' · '+t.local,room.voice))
  options.push(new Option(t.text,'text'));list.replaceChildren(...options)
  if(options.some(o=>o.value===selected))list.value=selected
  else if(selected==='text')list.value='text'
  $('audition').disabled=list.value==='text'
}
async function say(text,next,sound){
  const voice=$('voice').value
  if(!text||voice==='text'){next?.();return}
  const id=output()
  const fail=()=>{if(id===action){silence();warn(t.noVoice)}}
  delayed=setTimeout(fail,90000)
  try{
    if(voice.startsWith('os:')){
      const u=new SpeechSynthesisUtterance(text)
      u.voice=system.find(v=>'os:'+v.voiceURI===voice)
      if(!u.voice)throw Error()
      u.lang=u.voice.lang;u.rate=1.07
      u.onstart=()=>{if(id===action)sound?.()};u.onend=()=>done(id,next);u.onerror=fail
      speechSynthesis.speak(u);return
    }
    const ac=ctx||(standalone??=new AudioContext({sampleRate:24000}))
    await ac.resume()
    if(action!==id)return
    controller=new AbortController()
    const res=await fetch('/speak',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text}),signal:controller.signal})
    if(!res.ok)throw Error()
    const reader=res.body.getReader()
    let cursor=0,tail=new Uint8Array(),finished=false,active=0
    const finish=()=>{if(finished&&!active)done(id,next)}
    while(id===action){
      const {value,done:ended}=await reader.read()
      if(id!==action)return
      const bytes=new Uint8Array(tail.length+(value?.length||0))
      bytes.set(tail);if(value)bytes.set(value,tail.length)
      if(bytes.length>=30720||ended&&bytes.length){
        const size=bytes.length-bytes.length%4
        if(!size)throw Error()
        const buffer=ac.createBuffer(1,size/4,24000)
        buffer.copyToChannel(new Float32Array(bytes.buffer,0,size/4),0)
        const s=ac.createBufferSource()
        s.buffer=buffer;s.playbackRate.value=1.1;s.connect(ac.destination);sources.push(s)
        s.onended=()=>{active--;s.disconnect();finish()}
        active++
        cursor=Math.max(cursor,ac.currentTime+.025)
        s.start(cursor);sound?.(1000*(cursor-ac.currentTime));sound=null
        cursor+=buffer.duration/1.1;tail=bytes.slice(size)
      }else tail=bytes
      if(ended){if(!cursor)throw Error();finished=true;finish();break}
    }
  }catch{fail()}
}
function renderTimes(){
  const rows=get(key+'times',[]),last=rows.at(-1)
  if(!last)return
  const subset=rows.filter(r=>r.session===last.session&&r.route===last.route).map(r=>r.total).sort((a,b)=>a-b)
  const m=subset.length>>1
  const sec=n=>(n/1000).toLocaleString(en?'en-US':'pt-BR',{minimumFractionDigits:2,maximumFractionDigits:2})+' s'
  $('timings').hidden=false
  $('median').textContent=route(last.route)+' · '+sec(last.total)+' · '+t.median+' '+sec((subset[m]+subset[(subset.length-1)>>1])/2)+' ('+subset.length+')'
  $('measurements').replaceChildren(...rows.reverse().map(r=>make('p','',clock((r.at-r.session)/1000)+' · '+route(r.route)+' #'+r.num+' · '+sec(r.total)+' · '+t.delay+' '+sec(r.pause)+' · '+t.teacher+' '+sec(r.teacher)+' · '+t.voiceTime+' '+sec(r.voice)+(r.stats?.turn!=null?' · '+t.turn+' '+sec(r.stats.turn)+' · '+t.bridge+' '+sec(r.stats.bridge):''))))
}
function feedback(m){
  if(!live||(solo&&!['entry','note'].includes(m.route)))return
  const rec=pending.get(m.num),reply=performance.now()
  pending.delete(m.num)
  if(m.route==='teacher')for(const n of pending.keys())if(n<m.num)pending.delete(n)
  const sound=(lag=0)=>{
    if(!rec)return
    const first=performance.now()+Math.max(0,lag)
    const row={num:m.num,pause:Math.round(rec.heard-rec.end),teacher:Math.round(reply-rec.heard),voice:Math.round(first-reply),total:Math.round(first-rec.end)}
    if(!solo)post('metric:'+JSON.stringify(row))
    save(key+'times',[...get(key+'times',[]),{...row,session:started,at:Date.now(),route:m.route,stats:m.stats}].slice(-100))
    renderTimes()
  }
  const b=m.board,p=m.play
  const i=b?.index??p?.index??index
  if(b?.take&&m.num){
    const matched=recent.find(item=>item.num===m.num)
    if(matched)matched.unclassified=false
  }
  if(b?.scope&&['line','all'].includes(b.scope))$('scope').value=b.scope
  if(b&&Number.isInteger(i)&&lines[i]){
    const patch={}
    for(const k of ['text','note','cue'])if(typeof b[k]==='string')patch[k]=b[k]
    if(Number.isInteger(b.midi)&&b.midi>=36&&b.midi<=84)patch.midi=b.midi
    if(b.marks&&typeof b.marks==='object')patch.marks=b.marks
    change(i,patch)
    if(b.take&&m.num){picked='live'+m.num;tracks()}
  }else if(p?.track)focus(i)
  if(m.text){
    history.unshift({index,text:m.text})
    $('advice').textContent=(m.label?m.label+' · ':'')+m.text
    $('comments').querySelector('ol').prepend(make('li','',t.phrase+' '+(index+1)+' · '+m.text))
  }
  const instruction=()=>{
    const stamp=m.text?null:sound
    if(p?.midi||Array.isArray(p?.notes))piano(p.notes||[p.midi],stamp)
    else if(p?.track==='reference')play('A',0,false,null,stamp)
    else if(p?.track==='attempt'&&room.tracks.attempt){picked='attempt';tracks();if(selected().B?.key==='attempt')play('B',0,false,null,stamp)}
    else if(p?.num){
      const item=recent.find(r=>r.num===p.num)
      if(item)play('B',0,false,null,stamp,{...item,window:[0,item.duration]})
    }
  }
  say(m.text,instruction,sound)
}
function update(){
  $('badge').textContent=live?(solo?t.practice:t.live):online?t.ready:t.practice
  $('badge').classList.toggle('on',live||online)
  $('start').disabled=loading||!live&&busy
  $('start').textContent=live?t.pause:loading?t.joining:busy?t.busy:online?t.start:t.solo
  $('end').hidden=!live&&!loading
  $('privacy').textContent=(live?!solo:online)?t.privacy:t.soloPrivacy
  $('modeHelp').textContent=t[$('mode').value+'Hint']+($('mode').value==='fast'&&commands?' '+t.commands:'')
  if(!live&&!playing)status(t.off)
}
function stop(op='pause'){
  ++session
  post(op)
  if(ws){ws.onmessage=ws.onclose=null;ws.close();ws=null}
  live=loading=busy=false;silence()
  stream?.getTracks().forEach(tr=>tr.stop())
  node?.disconnect();src?.disconnect();ctx?.close().catch(()=>{})
  ctx=stream=node=src=null
  pending.clear();liveVoice=0;current=[];recent=[];$('save').disabled=false
  $('pitchLabel').textContent=''
  tracks();update();refresh()
}
function onMessage(e){
  lastMessage=Date.now()
  if(e.data instanceof Blob){if(waiting&&playing){waiting(e.data);waiting=null}return}
  const m=JSON.parse(e.data)
  if(m.kind==='busy'){stop();warn(t.busy);return}
  if(m.kind==='status'){
    online=m.online
    if(!online&&!solo){stop();warn(t.noServer);return}
    if(loading)post(solo?'practice':'calibrate')
    update()
  }else if(m.kind==='live'){
    live=true;loading=false;started=Date.now();$('clock').textContent='00:00'
    sync();post($('gate').value);update()
  }else if(m.kind==='stop'){stop('stop');warn(m.reason)}
  else if(m.kind==='level'&&live&&!playing){
    const hz=m.hz||0
    if(m.active&&!m.pause)liveVoice=performance.now()
    status(m.calibrating?t.noise:m.active?t.detected:pending.size?t.waiting:solo&&online?t.join:t.idle)
    if(m.active){
      current.push(hz?69+12*Math.log2(hz/440):0)
      if(current.length>2250)current.shift()
      $('pitchLabel').textContent=hz?noteName(Math.round(current.at(-1)))+' · '+Math.round(hz)+' Hz':''
      $('you').textContent=t.you;drawPitch()
    }else if(current.length){current=[];$('pitchLabel').textContent='';drawPitch()}
  }else if(m.kind==='heard'&&live){
    if(liveVoice&&(!solo||m.route!=='teacher'))pending.set(m.num,{end:liveVoice,heard:performance.now()})
    liveVoice=0;current=[]
    recent=recent.filter(r=>r.num>=m.oldest)
    const row={...m.trace,key:'live'+m.num,name:t.take+' '+m.num,index:m.index,num:m.num,scope:m.scope}
    row.unclassified=!solo&&m.route==='teacher'
    if(m.route!=='command')recent.unshift(row)
    if(solo||m.route==='note'||m.route==='entry')picked=row.key

    if(solo&&m.route==='teacher'&&['entry','note'].includes($('mode').value))$('advice').textContent=t.noPitch
    tracks()
  }else if(m.kind==='feedback')feedback(m)
  else if(m.kind==='saved'){
    recent=recent.filter(r=>r.num!==m.num);picked=m.item.key
    saved=[savedRow(m.item),...saved.filter(r=>r.key!==picked)]
    $('save').disabled=false;tracks()
  }else if(m.kind==='saveError'){$('save').disabled=false;warn(t.noSave)}
}
function savedRow(item){return {...item,name:t.saved+' · '+new Date(item.created).toLocaleString(en?'en-US':'pt-BR')}}
async function begin(){
  if(live||loading||busy)return
  silence();warn()
  const token=++session
  solo=!online;loading=true;update()
  try{
    ctx=new AudioContext({sampleRate:24000})
    await ctx.resume()
    if(session!==token)return
    const input=await navigator.mediaDevices.getUserMedia({audio:{channelCount:1,noiseSuppression:$('filter').checked,autoGainControl:false,echoCancellation:false}})
    if(session!==token){input.getTracks().forEach(tr=>tr.stop());return}
    stream=input
    stream.getAudioTracks()[0].onended=()=>{if(token===session){stop();warn(t.noMic)}}
    await ctx.audioWorklet.addModule('/mic.js')
    if(session!==token)return
    node=new AudioWorkletNode(ctx,'input')
    src=ctx.createMediaStreamSource(stream)
    node.port.onmessage=e=>{
      if(token!==session||!live||playing)return
      if(ws.bufferedAmount>240000){stop();warn(t.noServer);return}
      post(e.data)
    }
    src.connect(node);node.connect(ctx.destination)
    ws=new WebSocket('ws://'+location.host+'/live/'+room.id)
    ws.onmessage=e=>{if(session===token)onMessage(e)}
    ws.onclose=()=>{if(token===session){stop();warn(t.noServer)}}
    setTimeout(()=>{if(token===session&&loading){stop();warn(t.noServer)}},7000)
  }catch(e){if(token===session){stop();warn(e.name==='NotAllowedError'?t.permission:t.noMic)}}
}
async function refresh(){
  if(live||loading)return
  try{
    const res=await (await fetch('/room')).json()
    if(live||loading)return
    if(res.id!==room.id){busy=true;update();warn(t.retry);return}
    busy=res.occupied;online=res.online;commands=res.commands
    if(serverVoice!==res.voice){
      serverVoice=res.voice
      if(serverVoice==='failed')warn(t.noVoice)
    }
    update()
  }catch{if(!live&&!loading){busy=true;online=false;update();warn(t.noServer)}}
}
async function init(){
  room=await (await fetch('/lesson')).json()
  en=room.lang==='en';t=language(room.lang);key='canto.'+room.id+'.'
  document.documentElement.lang=en?'en':'pt-BR'
  document.title=room.plan.title+' · Canto'
  document.querySelectorAll('[data-t]').forEach(el=>el.textContent=t[el.dataset.t])
  for(const b of document.querySelectorAll('.close')){b.title=t.close;b.onclick=()=>b.closest('dialog').close()}
  const cached=get(key+'edit',null)
  lines=structuredClone(JSON.stringify(cached?.version)===JSON.stringify(room.plan)?cached.lines:room.plan.lines)
  index=room.plan.focus
  saved=room.takes.map(savedRow)
  $('eyebrow').textContent=t.heading;$('title').textContent=room.plan.title
  $('goal').textContent=room.plan.goal;$('review').textContent=room.plan.review
  $('settings').onclick=()=>$('options').showModal()
  $('history').onclick=()=>$('comments').showModal()
  $('editor').querySelector('form').onsubmit=e=>{
    e.preventDefault()
    const text=$('lyric').value.trim()
    if(!text)return
    change(index,{text,note:$('noteText').value,cue:$('cue').value,midi:+$('midi').value,marks:line().text===text?line().marks:{}})
    $('editor').close()
  }
  $('prev').title=t.previous;$('next').title=t.next
  $('prev').onclick=()=>focus((index>>2)*4-4);$('next').onclick=()=>focus((index>>2)*4+4)
  $('scope').onchange=()=>{silence();picked='';current=[];tracks();sync()}
  $('mode').onchange=()=>{sync();update()}
  $('gate').onchange=()=>post($('gate').value)
  $('filter').onchange=()=>{if(live||loading)stop()}
  $('pitch').onclick=e=>{
    const nearest=hoverNotes.reduce((a,b)=>Math.abs(a[0]-e.offsetY)<Math.abs(b[0]-e.offsetY)?a:b)
    piano([nearest[1]])
  }
  $('a').onclick=()=>play('A');$('b').onclick=()=>play('B')
  $('waveA').onclick=e=>play('A',e.offsetX/$('waveA').clientWidth)
  $('waveB').onclick=e=>play('B',e.offsetX/$('waveB').clientWidth)
  $('both').onclick=()=>pair()
  $('take').onchange=()=>{silence();picked=$('take').value;current=[];tracks()}
  $('save').onclick=()=>{
    const item=selected().B
    if(item?.num){$('save').disabled=true;post('save:'+item.num+':'+item.index)}
  }
  $('down').title='− '+t.octave;$('up').title='+ '+t.octave
  $('down').onclick=()=>{targetOct-=12;keys()};$('up').onclick=()=>{targetOct+=12;keys()}
  $('tonic').onclick=()=>piano([line().midi])
  $('start').onclick=()=>live?stop():begin()
  $('end').onclick=()=>stop('stop')
  $('silence').onclick=()=>silence()
  $('voice').onchange=()=>{silence();lastVoiceChoice=$('voice').value;fillVoices()}
  $('repeat').onclick=()=>say($('advice').textContent)
  $('audition').onclick=()=>say(t.sample)
  document.addEventListener('keydown',e=>{if(e.key==='Escape'){if(live||loading)stop();else silence()}})
  window.addEventListener('pagehide',()=>stop('stop'))
  window.speechSynthesis?.addEventListener('voiceschanged',fillVoices)
  $('loading').hidden=true;document.querySelector('main').hidden=false
  fillVoices();focus(index);renderTimes()
  new ResizeObserver(tracks).observe($('pitch'))
  await refresh()
  setInterval(()=>{
    if(!loading&&!live){refresh();return}
    if(!live)return
    post('ping');$('clock').textContent=clock((Date.now()-started)/1000)
    if(Date.now()-lastMessage>9000){stop();warn(t.noServer)}
  },1200)
}
init().catch(e=>{$('loading').hidden=false;$('loading').textContent='Canto · '+e.message})
