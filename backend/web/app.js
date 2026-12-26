'use strict'
const $ = id => document.getElementById(id)
const icons = {
 cup:'M6 3h12v5a6 6 0 0 1-12 0z M6 5H2q0 7 6 7 M18 5h4q0 7-6 7 M12 14v6m-5 1h10',
 target:'M21 12a9 9 0 1 1-9-9 M17 12a5 5 0 1 1-5-5 M12 12l9-9m-4 0v4h4',
 stars:'M10 3Q11 11 19 12Q11 13 10 21Q9 13 1 12Q9 11 10 3Z M19 2v6m-3-3h6',
 arrow:'M12 20V4m-7 7 7-7 7 7'
}
document.querySelectorAll('[data-icon]').forEach(el=>{
 el.innerHTML='<svg aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.9"><path d="'+icons[el.dataset.icon]+'"/></svg>'
})
function node(tag,text,cls){
 const el=document.createElement(tag)
 if(text!=null)el.textContent=text
 if(cls)el.className=cls
 return el
}
const path='/api/matches/demo'
let session=JSON.parse(sessionStorage.getItem('session')||'null')
let cursor=0, score, target, board=[], boardSeq=-1, history=[], messages=[], socket, delay=500
let pick='', selected='', busy=false, signup=false, view='feed', highlights=false, modal=''
const pending=new Map()
async function api(url,body){
 const r=await fetch(url,{method:body?'POST':'GET',signal:AbortSignal.timeout(10000),
  headers:{'Content-Type':'application/json',...(session?{Authorization:'Bearer '+session.token}:{})},
  body:body?JSON.stringify(body):undefined})
 const data=await r.json()
 if(!r.ok){
  if(r.status===401&&session){setUser(null);openModal('auth')}
  throw new Error(r.status===429?'Try again in '+r.headers.get('Retry-After')+' seconds.':
   typeof data.detail==='string'?data.detail:'Please check your input.')
 }
 return data
}
function chip(e){
 return node('span',e.wicket?'W':e.extra==='wide'?'Wd':e.extra?'Nb':e.runs,
  'chip '+(e.wicket?'out':e.bat_runs===6?'six':e.bat_runs===4?'four':''))
}
function renderScore(){
 const s=score
 $('bat').textContent=s.batting_team
 $('crest').textContent=s.batting_team[0]
 $('crest').classList.toggle('delhi',s.innings===2)
 $('innings').textContent=s.innings===1?'1st innings':'2nd innings'
 const nextScore=s.runs+'/'+s.wickets
 if($('score').textContent!==nextScore){
  $('score').textContent=nextScore
  $('score').classList.add('pulse')
  $('score').onanimationend=()=>$('score').classList.remove('pulse')
 }
 $('overs').textContent=s.overs+' / 20 ov'
 $('crr').textContent=s.run_rate.toFixed(2)
 let detail=s.target===null?'':s.complete?(s.runs>=s.target?' · Chase won':s.runs===s.first_innings?' · Tie':' · Chase lost'):' · Need '+(s.target-s.runs)+' off '+(120-s.legal_balls)
 $('opponent').textContent='vs '+s.bowling_team+detail
 const last=history.at(-1)
 const recent=last?history.filter(e=>e.cycle===s.cycle&&e.innings===s.innings&&e.over===last.over):[]
 $('balls').replaceChildren(...recent.map(chip))
 if(!recent.length)$('balls').textContent='Awaiting delivery'
 $('balls').scrollLeft=$('balls').scrollWidth
 $('stats').replaceChildren(node('p',s.batting_team+' · '+s.runs+'/'+s.wickets),
  table(['Batter','R','B','SR'],Object.entries(s.batters).filter(([,b])=>b.balls).map(([n,b])=>[n,b.runs,b.balls,(100*b.runs/b.balls).toFixed(1)])),
  node('p',s.first_innings===null?'First innings':'First innings · '+s.bowling_team+' '+s.first_innings+' runs'))
 renderFeed()
 renderPrediction()
}
function table(labels,rows){
 const t=node('table')
 for(const [i,row] of [labels,...rows].entries()){
  const tr=node('tr')
  for(const value of row)tr.append(node(i?'td':'th',value))
  t.append(tr)
 }
 return t
}
function renderFeed(){
 const list=history.slice().reverse().filter(e=>!highlights||e.wicket||e.bat_runs>=4)
 const rows=list.map(e=>{
  const row=node('div',null,'entry')
  row.setAttribute('role','listitem')
  const body=node('div')
  body.append(node('strong',e.commentary),node('small',e.scoreboard.batting_team+'  '+e.scoreboard.runs+'/'+e.scoreboard.wickets+
    (e.commentary_source==='groq_template'?' · AI commentary':' · Ball data')))
  row.append(node('time',e.over+'.'+e.ball),chip(e),body)
  return row
 })
 $('rows').replaceChildren(...(rows.length?rows:[node('p',highlights?'No recent boundaries or wickets.':'Waiting for the first ball…')]))
 const end=lastSummary
 $('summary').replaceChildren()
 if(end)$('summary').append(node('strong','Innings '+(end.innings||'')+' highlights'+(end.summary_source==='groq_selection'?' · AI':end.summary_source==='cached_order'?' · AI format':' · Ball data')),...end.summary.map(x=>node('p',x)))
}
function standings(items,seq){
 if(seq<boardSeq)return
 boardSeq=seq;board=items
 if(modal==='ranks')renderBoard()
}
function renderBoard(){
 $('ranking').replaceChildren(board.length?table(['Fan','Overs','Pts'],board.map((r,i)=>[(i+1)+'. '+r.name,r.scored,r.points])):node('p','Standings appear when the first predicted over ends.'))
}
function mergeChat(items){
 const atEnd=$('messages').scrollHeight-$('messages').scrollTop-$('messages').clientHeight<50
 messages=[...new Map([...messages,...items].map(x=>[x.id,x])).values()].sort((a,b)=>a.id-b.id).slice(-100)
 $('messages').replaceChildren(...messages.map(m=>{
  const p=node('p');p.append(node('strong',m.name),document.createTextNode(m.text));return p
 }))
 if(!messages.length)$('messages').textContent='Be the first to join the chat.'
 if(atEnd)$('messages').scrollTop=$('messages').scrollHeight
}
function enrich(item){
 const e=history.find(x=>x.seq===item.ball_seq)
 if(item.summary)rememberSummary({...item,innings:e?.innings})
 if(e&&item.commentary_source!=='fallback')Object.assign(e,{commentary:item.commentary,commentary_source:item.commentary_source})
 if(e&&['groq_selection','cached_order'].includes(item.summary_source))Object.assign(e,{summary:item.summary,summary_source:item.summary_source})
 if(!e&&item.ball_seq>cursor)pending.set(item.ball_seq,item)
}
function receive(e){
 if(e.type==='chat')return mergeChat([e])
 if(e.type==='insight'){enrich(e);renderFeed();saveMatch();return}
 if(e.type!=='ball'||e.seq<=cursor)return
 if(e.seq!==cursor+1){socket.close();return}
 cursor=e.seq
 rememberSummary(e);announce(e)
 history.push(e)
 if(history.length>60)history.shift()
 if(pending.has(cursor)){enrich(pending.get(cursor));pending.delete(cursor)}
 score=e.scoreboard;target=e.prediction_window
 if(e.leaderboard)standings(e.leaderboard,cursor)
 if(cursor>=liveAfter){renderScore();saveMatch()} // missed balls arrive in a burst: draw once, at the end
}
function status(text){
 $('status').textContent=text
 $('status').classList.toggle('online',text==='Live')
}
async function connect(){
 try{
  {
   const match=(await api('/api/matches')).find(m=>m.id==='demo')
   if(!match)throw new Error('Demo unavailable')
   liveAfter=match.seq
   // Away for more than an hour of play, or the match was reset: start from the current score.
   if(cursor>match.seq||match.seq-cursor>1500){score=null;history=[];lastSummary=null;pending.clear();boardSeq=-1}
   if(!score){
    score=match.scoreboard;target=match.prediction_window;cursor=Math.max(0,match.seq-40)
   }
   renderScore()
  }
  const ws=new WebSocket((location.protocol==='https:'?'wss://':'ws://')+location.host+'/ws?matchId=demo&since='+cursor)
  socket=ws
  ws.onmessage=event=>{if(ws===socket)receive(JSON.parse(event.data))}
  ws.onopen=async()=>{
   el('saved').textContent='';status('Live');delay=500;$('notice').textContent=''
   const from=Math.max(0,liveAfter-60)
   const sync=await Promise.allSettled([
    api(path+'/summaries').then(d=>{d.summaries.forEach(rememberSummary);renderFeed();saveMatch()}),
    api(path+'/chat?limit=100').then(d=>mergeChat(d.messages)),
    api(path+'/leaderboard').then(d=>standings(d.leaderboard,d.seq)),
    api(path+'/insights?since='+from).then(d=>{d.insights.forEach(enrich);renderFeed();saveMatch()})
   ])
   if(ws===socket&&sync.some(d=>d.status==='rejected'))$('notice').textContent='Some match details are unavailable. Refresh to retry.'
  }
  ws.onclose=event=>{
   if(ws!==socket)return
   if(event.code===1008){lastSummary=null;score=null;cursor=0;history=[];messages=[];boardSeq=-1;pending.clear()}
   retry()
  }
 }catch{retry()}
}
function retry(){
 status(navigator.onLine?'Retrying':'Offline')
 $('notice').textContent=score?'Showing the last saved score. Reconnecting…':'Waiting for a connection…'
 // A random part, so that fans who lost the same network don't all return in the same instant.
 clearTimeout(retryTimer);retryTimer=setTimeout(connect,delay*(.5+Math.random()/2));delay=Math.min(delay*2,8000)
}
function renderPrediction(){
 if(!target)return
 const key=[session?.user.id,target.cycle,target.innings,target.over].join(':')
 if(key!==selected){selected=key;pick=''}
 const saved=sessionStorage.getItem('pick:'+key)
 $('window').textContent='Runs in over '+(target.over+1)+(target.innings!==score.innings?' · next innings':'')+'?'
 for(const button of $('picks').children){
  button.setAttribute('aria-pressed',button.dataset.bucket===(saved||pick))
  button.disabled=!!saved||busy
 }
 $('lock').disabled=!!saved||busy||!pick
 $('lock').textContent=saved?'Prediction locked':busy?'Saving…':'Lock prediction'
 $('prediction').textContent=saved?'Your pick: '+saved+' runs':'Exact +10 pts · Adjacent +3 pts'
}
for(const button of $('picks').children)button.onclick=()=>{pick=button.dataset.bucket;renderPrediction()}
$('lock').onclick=async()=>{
 if(!session)return openModal('auth')
 const key=selected, bucket=pick
 busy=true;renderPrediction()
 let error
 try{await api(path+'/predictions',{...target,bucket});sessionStorage.setItem('pick:'+key,bucket)}
 catch(e){error=e.message}
 finally{busy=false;renderPrediction();if(error)$('prediction').textContent=error}
}
function setUser(data){
 const previousPick=pick
 const wasGuest=!session
 session=data
 if(data)sessionStorage.setItem('session',JSON.stringify(data))
 else sessionStorage.removeItem('session')
 $('auth').textContent=data?data.user.name:'Sign in'
 $('simulate').hidden=data?.user.role!=='admin'
 renderPrediction()
 if(wasGuest&&data&&previousPick){pick=previousPick;renderPrediction()}
}
function openModal(kind){
 modal=kind
 $('login').hidden=kind!=='auth'||!!session
 $('logout').hidden=kind!=='auth'||!session
 $('ranking').hidden=kind!=='ranks'
 $('heading').textContent=kind==='ranks'?'Leaderboard':session?.user.name||(signup?'Create account':'Sign in')
 $('error').textContent=''
 $('nameLabel').hidden=!signup
 $('login').elements.namedItem('name').required=signup
 $('login').elements.password.autocomplete=signup?'new-password':'current-password'
 $('submit').textContent=signup?'Create account':'Sign in'
 $('switch').textContent=signup?'Already registered? Sign in':'New here? Create an account'
 if(kind==='ranks')renderBoard()
 if(!$('modal').open)$('modal').showModal()
}
$('auth').onclick=()=>openModal('auth')
$('ranks').onclick=()=>openModal('ranks')
$('close').onclick=()=>$('modal').close()
$('modal').onclose=()=>{modal=''}
$('switch').onclick=()=>{signup=!signup;openModal('auth')}
$('logout').onclick=()=>{setUser(null);signup=false;$('modal').close()}
$('login').onsubmit=async e=>{
 e.preventDefault()
 const data=Object.fromEntries(new FormData(e.target))
 if(!signup)delete data.name
 $('submit').disabled=true
 try{setUser(await api('/api/auth/'+(signup?'signup':'login'),data));signup=false;e.target.reset();$('modal').close()}
 catch(err){$('error').textContent=err.message}
 finally{$('submit').disabled=false}
}
$('simulate').onclick=async()=>{try{await api(path+'/simulate',{})}catch(e){$('notice').textContent=e.message}}
$('filter').onclick=()=>{highlights=!highlights;$('filter').setAttribute('aria-pressed',highlights);renderFeed()}
function show(name){
 view=name
 for(const b of document.querySelectorAll('[data-view]')){
  const active=b.dataset.view===name
  b.setAttribute('aria-pressed',active)
  const pane=$(b.dataset.view)
  if(b.classList.contains('mobile'))pane.classList.toggle('active',active)
  else pane.hidden=!active
 }
 if(name==='chat')$('messages').scrollTop=$('messages').scrollHeight
}
document.querySelectorAll('[data-view]').forEach(b=>b.onclick=()=>show(b.dataset.view))
matchMedia('(max-width:800px)').onchange=e=>{if(!e.matches&&['predict','ask'].includes(view))show('feed')}
$('post').onsubmit=async e=>{
 e.preventDefault()
 if(!session)return openModal('auth')
 const [input,button]=e.target.elements
 button.disabled=true;$('chatResult').textContent='Checking message…'
 try{mergeChat([await api(path+'/chat',{text:input.value})]);input.value='';$('chatResult').textContent=''}
 catch(err){$('chatResult').textContent=err.message}
 finally{button.disabled=false}
}
$('question').onsubmit=async e=>{
 e.preventDefault()
 const [input,button]=e.target.elements
 if(button.disabled)return
 const readBack=voiceQuestion;voiceQuestion=false;$('read').hidden=true;$('mic').disabled=true
 button.disabled=true;$('answer').textContent='Checking match data…'
 try{
  const data=await api(path+'/ask',{question:input.value})
  spokenAnswer=data.answer
  $('read').hidden=!window.speechSynthesis
  if(readBack)speak(data.answer)
  $('answer').textContent=data.answer+(data.source==='refusal'?'':' · Ball #'+data.seq+(data.source==='groq'?' · AI selection':' · Ball data'))
 }catch(err){$('answer').textContent=err.message}
 finally{button.disabled=false;$('mic').disabled=false}
}
for(const b of $('prompts').children)b.onclick=()=>{$('question').elements[0].value=b.textContent;$('question').requestSubmit()}
let retryTimer
addEventListener('offline',()=>{socket?.close();status('Offline');$('notice').textContent='Offline · Showing the last saved score.'})
addEventListener('online',()=>{clearTimeout(retryTimer);if(!socket||socket.readyState>=2)connect()})
restoreMatch();setUser(session);connect()
