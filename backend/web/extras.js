'use strict'
const el=id=>document.getElementById(id)
let registration,installPrompt,voiceOn=false,alertsOn=false,lastSummary=null,liveAfter=Infinity
const offlineKey='krikbuzz:last:v1'
if('serviceWorker' in navigator)navigator.serviceWorker.register('/sw.js').then(r=>registration=r).catch(()=>{el('feedback').textContent='Offline mode unavailable.'})
window.addEventListener('beforeinstallprompt',e=>{
 e.preventDefault();installPrompt=e;el('install').hidden=false
})
el('install').onclick=async()=>{await installPrompt.prompt();installPrompt=null;el('install').hidden=true}
function toggle(id,on,label){
 el(id).setAttribute('aria-pressed',String(on))
 el(id).textContent=label
}
function speak(text){
 if(!window.speechSynthesis)return
 const line=new SpeechSynthesisUtterance(text)
 line.lang='en-IN'
 speechSynthesis.cancel()
 speechSynthesis.speak(line)
}
el('voice').onclick=()=>{
 if(!window.speechSynthesis||!window.SpeechSynthesisUtterance){
  el('feedback').textContent='Speech is unavailable in this browser.';return
 }
 voiceOn=!voiceOn
 toggle('voice',voiceOn,voiceOn?'Stop listening':'Listen')
 if(voiceOn)speak(history.at(-1)?.commentary||'Waiting for the next ball')
 else speechSynthesis.cancel()
}
function alertState(on){
 alertsOn=on;toggle('alerts',on,on?'Wickets on':'Wicket alerts')
}
if('serviceWorker' in navigator)navigator.serviceWorker.ready.then(async reg=>{
 registration=reg
 if(reg.pushManager)alertState(!!await reg.pushManager.getSubscription())
}).catch(()=>{})
el('alerts').onclick=async()=>{
 const msg=el('feedback')
 if(!registration?.pushManager||!window.Notification){
  msg.textContent='Web Push unavailable. On iPhone, add this app to your Home Screen first.';return
 }
 if(!session&&!alertsOn){openModal('auth');return}
 el('alerts').disabled=true
 try{
  if(alertsOn){
   const sub=await registration.pushManager.getSubscription()
   if(sub&&!await sub.unsubscribe())throw Error('Please retry disabling notifications.')
   alertState(false);msg.textContent='Wicket notifications off.'
   const id=localStorage.getItem('push-id')
   if(session&&id)await fetch('/api/push/'+encodeURIComponent(id),{method:'DELETE',headers:{Authorization:'Bearer '+session.token}})
   localStorage.removeItem('push-id')
   return
  }
  if(await Notification.requestPermission()!=='granted')throw Error('Enable notifications in site settings to receive wickets.')
  const {key}=await api('/api/push/key')
  const sub=await registration.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:key})
  try{
   const saved=await api('/api/push',sub.toJSON())
   localStorage.setItem('push-id',saved.id)
  }catch(err){await sub.unsubscribe();throw err}
  alertState(true);msg.textContent='Wickets will be sent to this device.'
 }catch(err){msg.textContent=err.message}
 finally{el('alerts').disabled=false}
}
function announce(e){
 if(voiceOn&&e.seq>liveAfter&&Date.now()-Date.parse(e.timestamp)<10000)speak(e.commentary)
}
let recognition,voiceQuestion=false,spokenAnswer=''
el('mic').onclick=()=>{
 const Engine=window.SpeechRecognition||window.webkitSpeechRecognition
 if(!Engine){el('answer').textContent='Voice input is unavailable here. Type a question or use keyboard dictation.';return}
 if(recognition){recognition.abort();return}
 const reset=()=>{recognition=null;toggle('mic',false,'Ask by voice')}
 try{
  if(voiceOn)el('voice').click()
  window.speechSynthesis?.cancel()
  const rec=recognition=new Engine()
  rec.lang='en-IN';rec.interimResults=false;rec.continuous=false
  rec.onresult=e=>{
   el('question').elements[0].value=e.results[0][0].transcript.trim().slice(0,300)
   voiceQuestion=true;el('question').requestSubmit()
  }
  rec.onerror=()=>{el('answer').textContent='Could not hear you. Check microphone access or type your question.'}
  rec.onend=reset
  rec.start();toggle('mic',true,'Listening… Stop')
 }catch{reset();el('answer').textContent='Microphone unavailable. Type your question.'}
}
el('read').onclick=()=>speak(spokenAnswer)
function rememberSummary(e){
 if(!e?.summary)return
 const seq=e.ball_seq??e.seq
 if(!lastSummary||seq>lastSummary.seq||(seq===lastSummary.seq&&['groq_selection','cached_order'].includes(e.summary_source))){
  lastSummary={seq,summary:e.summary,summary_source:e.summary_source,innings:e.innings??lastSummary?.innings}
 }
}
function saveMatch(){
 if(!history.length||!score)return
 try{
  const events=history.slice(-40).map(({leaderboard,...e})=>e)
  localStorage.setItem(offlineKey,JSON.stringify({events,lastSummary}))
  el('saved').textContent='Saved on device'
 }catch{el('saved').textContent='Storage unavailable'}
}
function restoreMatch(){
 try{
  const saved=JSON.parse(localStorage.getItem(offlineKey))
  if(!saved?.events?.length)return
  history=saved.events;lastSummary=saved.lastSummary
  const last=history.at(-1)
  score=last.scoreboard;cursor=last.seq;target=last.prediction_window
  renderScore()
 }catch{history=[];score=null;cursor=0;lastSummary=null}
}
