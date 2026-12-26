const cacheName='krikbuzz-ui-v1'
const shell=['/','/app.js','/extras.js','/style.css','/stadium.js','/manifest.webmanifest','/icon-192.png','/icon-512.png']
self.addEventListener('install',e=>e.waitUntil((async()=>{
 const c=await caches.open(cacheName)
 await c.addAll(shell)
 await self.skipWaiting()
})()))
self.addEventListener('activate',e=>e.waitUntil((async()=>{
 for(const key of await caches.keys())if(key.startsWith('krikbuzz-ui-')&&key!==cacheName)await caches.delete(key)
 await self.clients.claim()
})()))
self.addEventListener('fetch',e=>{
 const url=new URL(e.request.url)
 if(e.request.method!=='GET'||url.origin!==location.origin||!shell.includes(url.pathname))return
 e.respondWith((async()=>{
  const cache=await caches.open(cacheName)
  try{
   const r=await fetch(e.request)
   if(r.ok && (url.pathname!=='/'||(await r.clone().text()).includes('Krikbuzz Live'))) {
    await cache.put(url.pathname,r.clone()).catch(()=>{})
    return r
   }
   return (await cache.match(url.pathname))||r
  }catch{return (await cache.match(url.pathname))||Response.error()}
 })())
})
self.addEventListener('notificationclick',e=>{
 e.notification.close()
 e.waitUntil((async()=>{
  const tabs=await self.clients.matchAll({type:'window'})
  if(tabs.length)return tabs[0].focus()
  return self.clients.openWindow('/')
 })())
})
self.addEventListener('push',event=>{
 const data=event.data.json()
 event.waitUntil(self.registration.showNotification('Wicket!',{
  body:data.body,icon:'/icon-192.png',tag:'wicket-'+data.seq
 }))
})
