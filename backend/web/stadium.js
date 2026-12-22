// Original twilight ground, painted once at high resolution.
(()=>{
const c=document.querySelector('canvas').getContext('2d')
c.scale(2,2)
let seed=73
const rand=()=> (seed=seed*16807%2147483647)/2147483647
function rect(x,y,w,h,color){c.fillStyle=color;c.fillRect(x,y,w,h)}
function glow(x,y,r,color){
 const g=c.createRadialGradient(x,y,0,x,y,r)
 g.addColorStop(0,color);g.addColorStop(1,'transparent')
 rect(x-r,y-r,r*2,r*2,g)
}
function oval(x,y,w,h,color){
 c.beginPath();c.ellipse(x,y,w,h,0,0,Math.PI*2);c.fillStyle=color;c.fill()
}
let sky=c.createLinearGradient(0,0,0,200)
;['#241754','#5534a2','#ad64bf','#ffb99a'].forEach((v,i)=>sky.addColorStop(i/3,v))
rect(0,0,750,260,sky)
for(let i=0;i<240;i++)rect(rand()*750,rand()*135,rand()*1.4,1,'#fffeff80')
for(let i=0;i<50;i++)oval(rand()*750,80+rand()*70,rand()*85,rand()*2,'#ffb1db18')
oval(527,107,24,24,'#ffcfb3')
for(let i=0;i<110;i++){
 let x=i*7,y=127+rand()*40
 rect(x,y,10,50,'#452968')
 for(let j=0;j<6;j++)rect(x+rand()*9,y+rand()*32,1,2,'#ffdbb077')
}
for(const [x,y,k] of [[232,43,.86],[606,79,.6],[716,13,1.16],[394,93,.48]]){
 c.save();c.translate(x,y);c.scale(k,k)
 rect(-4,0,8,180,'#24183f')
 c.rotate(x>500?-.15:.15);rect(-33,-15,66,30,'#24183f')
 for(let i=-4;i<=4;i++)for(let j=-1;j<=1;j++)oval(i*7,j*8,2.85,3.3,'#fff')
 c.globalCompositeOperation='screen';glow(0,0,80,'#dad6ff');glow(0,0,38,'#fffffd')
 c.restore()
}
for(let x=0;x<750;x++){
 let y=152-(x-452)**2*.00048
 rect(x,y,1,180,'#181636')
 for(let k=0;k<3;k++){
  let t=y+k*22
  rect(x,t,1,2,'#c2acff')
  rect(x,t+3,1,4,'#483288')
  for(let j=0;j<7;j++)rect(x,t+7+rand()*14,1,rand()*1.8,['#ffce98','#dbccfd','#9e71bd','#54459c'][j%4])
 }
}
oval(453,276,346,61,'#afa5fc');oval(453,277,345,60,'#097e73')
c.save();c.clip()
for(let x=90;x<810;x+=54)rect(x,211,26,60,'#56cb9566')
oval(453,257,135,20,'#dcffdc90');oval(453,257,133,19,'#208d70')
rect(444,245,18,30,'#deb887');rect(445,248,16,1,'white');c.restore()
for(let i=0;i<10;i++){let x=250+rand()*400,y=228+rand()*32;rect(x,y,2,5,'#302354');rect(x,y-2,2,2,'#fff')}
})()
