// NEXIA: independent animation and audio effects. MIRA field shader is in mira-field.js.
let fieldGL,fieldProgram,fieldUniforms,fieldVA,fx,rb,viewW=1,viewH=1,fxDpr=1;
let bootTime=0,ignited=false,bolts=[],shockStart=-99,strikePower=0,fxTime=0,fieldLast=-1, soundOn=false,audioCtx=null;
const clamp=(x,a=0,b=1)=>Math.max(a,Math.min(b,x));
const smooth=(a,b,x)=>{const q=clamp((x-a)/(b-a));return q*q*(3-2*q);};
const fract=x=>x-Math.floor(x), rand=(n)=>fract(Math.sin(n*127.1+311.7)*43758.5453);
const lerp=(a,b,t)=>a+(b-a)*t;
function bootLabel(){return bootTime<1.5?'SEED / IGNITION':bootTime<2.2?'COSMIC VORTEX':bootTime<5.75?'PARTICLE MATERIALIZATION':bootTime<6.5?'ELECTRIC IGNITION':'FIELD STABILIZATION';}
function initFX(){
 fx=$('effects').getContext('2d');rb=$('ribbons').getContext('2d');
 const fc=$('field'); fieldGL=fc.getContext('webgl',{alpha:false,antialias:false,powerPreference:'high-performance'});
 if(!fieldGL)throw Error('MIRA background WebGL unavailable');
 const g=fieldGL;function sh(type,src){const s=g.createShader(type);g.shaderSource(s,src);g.compileShader(s);if(!g.getShaderParameter(s,g.COMPILE_STATUS))throw Error(g.getShaderInfoLog(s));return s;}
 fieldProgram=g.createProgram();g.attachShader(fieldProgram,sh(g.VERTEX_SHADER,'attribute vec2 a; void main(){gl_Position=vec4(a,0.,1.);}'));g.attachShader(fieldProgram,sh(g.FRAGMENT_SHADER,MIRA_FIELD_FS));g.linkProgram(fieldProgram);if(!g.getProgramParameter(fieldProgram,g.LINK_STATUS))throw Error(g.getProgramInfoLog(fieldProgram));g.useProgram(fieldProgram);
 const b=g.createBuffer();g.bindBuffer(g.ARRAY_BUFFER,b);g.bufferData(g.ARRAY_BUFFER,new Float32Array([-1,-1,1,-1,-1,1,-1,1,1,-1,1,1]),g.STATIC_DRAW);const a=g.getAttribLocation(fieldProgram,'a');g.enableVertexAttribArray(a);g.vertexAttribPointer(a,2,g.FLOAT,false,0,0);
 fieldUniforms={};for(const k of ['iRes','iTime','iField','iMatter','iCenter','iRing','iClear','iSpread','iState','iEnergy','iDebug','iAlpha','iNear','iHotLo'])fieldUniforms[k]=g.getUniformLocation(fieldProgram,k);
 resizeFX();
 $('sound').onclick=async()=>{soundOn=!soundOn;$('sound').setAttribute('aria-pressed',String(soundOn));$('sound').textContent=soundOn?'Sound on':'Sound off';if(soundOn){try{audioCtx ||=new (window.AudioContext||window.webkitAudioContext)();await audioCtx.resume();}catch(e){soundOn=false;$('sound').textContent='Sound unavailable';$('sound').setAttribute('aria-pressed','false');}}};
 $('zap').onclick=()=>strikeAt(viewW*.12,viewH*.28);
}
function resizeFX(){viewW=canvas.clientWidth;viewH=canvas.clientHeight;fxDpr=Math.min(devicePixelRatio||1,1.5);for(const id of ['ribbons','effects']){const c=$(id);c.width=Math.max(1,Math.round(viewW*fxDpr));c.height=Math.max(1,Math.round(viewH*fxDpr));}for(const c of [fx,rb])c.setTransform(fxDpr,0,0,fxDpr,0,0);
 const k=Math.min(.70,1000/Math.max(viewW,1));$('field').width=Math.max(1,Math.round(viewW*k));$('field').height=Math.max(1,Math.round(viewH*k));fieldLast=-1;
}
function artPoint(x,y){const scale=Math.min(viewW/W,viewH/H);return [(viewW-W*scale)*.5+x*W*scale,(viewH-H*scale)*.5+y*H*scale];}
function paintField(t){const g=fieldGL,c=$('field');g.viewport(0,0,c.width,c.height);g.useProgram(fieldProgram);const f=(k,v)=>g.uniform1f(fieldUniforms[k],v),v=(k,x,y)=>g.uniform2f(fieldUniforms[k],x,y);const core=artPoint(.507,.685),fade=.10+.90*smooth(4.6,7.8,bootTime);v('iRes',c.width,c.height);v('iCenter',core[0]/viewW,1-core[1]/viewH);f('iTime',t);f('iField',fade);f('iMatter',fade*(1+strikePower*.20));f('iRing',.27);f('iClear',0);f('iSpread',.72);f('iState',to);f('iEnergy',strikePower);f('iDebug',0);f('iAlpha',+$('fog').value/100);f('iNear',1.45);f('iHotLo',.64);g.drawArrays(g.TRIANGLES,0,6);}
function pathLine(c,pts){c.beginPath();c.moveTo(pts[0][0],pts[0][1]);for(let i=1;i<pts.length;i++)c.lineTo(pts[i][0],pts[i][1]);}
function glow(c,x,y,r,alpha){if(r<=0||alpha<=0)return;const g=c.createRadialGradient(x,y,0,x,y,r);g.addColorStop(0,`rgba(255,245,255,${alpha})`);g.addColorStop(.10,`rgba(214,157,255,${alpha*.72})`);g.addColorStop(.36,`rgba(154,64,255,${alpha*.25})`);g.addColorStop(1,'rgba(87,25,190,0)');c.fillStyle=g;c.fillRect(x-r,y-r,r*2,r*2);}
// Independent moving ribbon paths: harmonic displacement, tapered cores, travelling light.
function drawOrbit(t,strength){
 const c=artPoint(.507,.28), ex=artPoint(.94,.28)[0]-c[0],ey=ex*.245;
 const tilt=.23,ct=Math.cos(tilt),st=Math.sin(tilt);
 function point(a,scale=1){const x=Math.cos(a)*ex*scale,y=Math.sin(a)*ey*scale;return [c[0]+x*ct-y*st,c[1]+x*st+y*ct];}
 rb.save();rb.globalCompositeOperation='lighter';
 for(let k=0;k<2;k++){let pts=[];for(let i=0;i<=160;i++)pts.push(point(i/160*Math.PI*2,1+k*.032));pathLine(rb,pts);rb.strokeStyle=`rgba(54,105,255,${strength*.14})`;rb.lineWidth=7;rb.stroke();rb.strokeStyle=`rgba(103,170,255,${strength*.65})`;rb.lineWidth=1.15;rb.stroke();}
 for(let j=0;j<2;j++){let p=point(t*(j?.18:.24)+j*3.14+1.5),r=Math.max(4,ex*.045);glow(rb,p[0],p[1],r*2.3,strength*.5);let g=rb.createRadialGradient(p[0]-r*.35,p[1]-r*.4,r*.04,p[0],p[1],r);g.addColorStop(0,'#e6b4ff');g.addColorStop(.25,'#794bde');g.addColorStop(.8,'#23105c');g.addColorStop(1,'#c383ff');rb.globalAlpha=strength;rb.fillStyle=g;rb.beginPath();rb.arc(p[0],p[1],r,0,Math.PI*2);rb.fill();}
 rb.restore();
}
function ribbons(t){rb.clearRect(0,0,viewW,viewH);if(compare)return;const strength=(.12+.88*smooth(4.5,7.8,bootTime))*(+$('effectsLevel').value/100),s=Math.min(viewW,viewH);rb.globalCompositeOperation='lighter';
 for(let j=0;j<3;j++){const pts=[];for(let k=0;k<=144;k++){const u=k/144;const x=(u*1.16-.08)*viewW;const y=viewH*(.17+j*.18)+s*(.145*Math.sin(u*8.2+t*.19+j*1.75)+.075*Math.sin(u*4.8-t*.16+j*2.3));pts.push([x,y]);}
 for(let k=0;k<19;k++){const z=k/18-.5, pp=pts.map((p,i)=>{const u=i/144,spread=s*(.009+.042*Math.pow(.5+.5*Math.sin(u*8.5-t*.17+j*2),2))*Math.sin(Math.PI*u);return [p[0],p[1]+z*spread];});pathLine(rb,pp);rb.lineWidth=Math.max(.45,s*.00095);rb.strokeStyle=`rgba(169,121,232,${strength*(.025+.055*Math.pow(Math.abs(z)*2,5))})`;rb.stroke();}
 for(const z of [-.5,.5]){const pp=pts.map((p,i)=>{const u=i/144;return [p[0],p[1]+z*s*(.009+.042*Math.pow(.5+.5*Math.sin(u*8.5-t*.17+j*2),2))*Math.sin(Math.PI*u)];});pathLine(rb,pp);rb.lineWidth=.65;rb.strokeStyle=`rgba(212,183,255,${strength*.26})`;rb.stroke();}
 }
 for(let j=0;j<100;j++){const x=fract(rand(j+12)+t*(.001+rand(j+3)*.002))*viewW,y=fract(rand(j+77)+Math.sin(t*.2+j)*.015)*viewH;rb.fillStyle=`rgba(230,208,255,${strength*(.17+.45*rand(j+9))*(.55+.45*Math.sin(t*1.2+j))})`;rb.beginPath();rb.arc(x,y,.35+rand(j+17)*.55,0,Math.PI*2);rb.fill();}rb.globalCompositeOperation='source-over';drawOrbit(t,smooth(4.0,7.4,bootTime)*strength);}
function boltPath(a,b,levels,amp,seed){let pts=[a,b];for(let i=0;i<levels;i++){let next=[pts[0]];for(let j=0;j<pts.length-1;j++){const p=pts[j],q=pts[j+1],dx=q[0]-p[0],dy=q[1]-p[1],l=Math.hypot(dx,dy)||1;const off=(rand(seed+i*79+j*13)-.5)*amp*Math.pow(.56,i);next.push([(p[0]+q[0])*.5-dy/l*off,(p[1]+q[1])*.5+dx/l*off],q);}pts=next;}return pts;}
function makeBolt(a,b,seed){let main=boltPath(a,b,6,Math.min(viewW,viewH)*.12,seed),branches=[];for(let j=0;j<4;j++){const n=10+Math.floor(rand(seed+j+19)*43),p=main[n],r=main[Math.min(64,n+8)];const k=(j%2?1:-1);branches.push(boltPath(p,[lerp(p[0],r[0],.8)+k*(30+rand(seed+j)*65),lerp(p[1],r[1],.8)+(rand(seed+j+7)-.4)*80],4,23,seed+j*39));}return {main,branches,born:fxTime,seed};}
function thunder(){if(!soundOn||!audioCtx)return;try{const a=audioCtx,now=a.currentTime,dur=.85,n=Math.floor(a.sampleRate*dur),buf=a.createBuffer(1,n,a.sampleRate),data=buf.getChannelData(0);let low=0;for(let i=0;i<n;i++){const white=Math.random()*2-1;low=(low+.14*white)/1.14;const t=i/n;data[i]=(low*.72+white*.16*Math.exp(-t*19))*Math.exp(-t*5);}const src=a.createBufferSource(),filter=a.createBiquadFilter(),gain=a.createGain();src.buffer=buf;filter.type='lowpass';filter.frequency.setValueAtTime(1250,now);filter.frequency.exponentialRampToValueAtTime(125,now+.7);gain.gain.value=.28;src.connect(filter).connect(gain).connect(a.destination);src.start();}catch(e){console.warn(e);}}
function strikeAt(x,y){if(!ready||compare)return;const face=artPoint(.507,.29),core=artPoint(.507,.685),near=Math.hypot(x-face[0],y-face[1])<viewH*.25;const end=near?face:core;const start=(Math.hypot(x-end[0],y-end[1])<30)?[x-viewW*.26,y-viewH*.16]:[x,y];bolts.push(makeBolt(start,end,Math.random()*10000));if(bolts.length>7)bolts.shift();shockStart=fxTime;strikePower=1;thunder();}
function ignite(){const c=artPoint(.507,.685);for(let j=0;j<3;j++){let a=j*2.094+.4;bolts.push(makeBolt([c[0]+Math.cos(a)*viewW*.37,c[1]+Math.sin(a)*viewH*.40],c,97+j*101));}shockStart=fxTime;strikePower=1;thunder();}
function paintFX(t){fx.clearRect(0,0,viewW,viewH);if(compare)return;const s=Math.min(viewW,viewH),core=artPoint(.507,.685),x=core[0],y=core[1],strength=+$('effectsLevel').value/100;fx.globalCompositeOperation='lighter';
 if(bootTime<5.75){const pulse=.6+.4*Math.sin(bootTime*8),alpha=smooth(0,.45,bootTime)*(1-smooth(3.9,5.75,bootTime));glow(fx,x,y,s*(.06+.09*smooth(.5,2.2,bootTime)),alpha*.8);glow(fx,x,y,s*.023,alpha);fx.fillStyle=`rgba(255,248,255,${alpha})`;fx.beginPath();fx.arc(x,y,s*.004*(1+pulse*.3),0,Math.PI*2);fx.fill();const spiral=smooth(.55,2.0,bootTime)*(1-smooth(2.7,5.1,bootTime));for(let j=0;j<1850;j++){let r=Math.pow(rand(j+7),.75)*s*.27*smooth(.5,2.6,bootTime),a=(j%4)*Math.PI/2+r/s*34+bootTime*2.2+(rand(j+8)-.5)*.48;let px=x+Math.cos(a)*r,py=y+Math.sin(a)*r*.48;fx.fillStyle=`rgba(${j%7===0?'255,237,216':'123,178,255'},${spiral*(.14+.7*rand(j+13))})`;fx.fillRect(px,py,.5+rand(j+31)*1.3,.5+rand(j+31)*1.3);}}
 if(bootTime<5.6){const q=smooth(.45,2.1,bootTime)*(1-smooth(3.8,5.6,bootTime));for(let i=0;i<4;i++){let r=s*(.045+i*.043)*smooth(.2,2.6,bootTime);fx.beginPath();fx.ellipse(x,y,r,r*.38,-.28,bootTime*1.4+i,bootTime*1.4+i+4.8);fx.strokeStyle=`rgba(104,160,255,${q*(.22-i*.035)})`;fx.lineWidth=1.3;fx.stroke();}glow(fx,x,y,s*.14,q*.35);}
 // Expanding shockwave with faint trailing ring.
 const age=t-shockStart;if(age>=0&&age<1.6){const q=age/1.6,r=s*(.025+q*.78),a=Math.pow(1-q,2)*strength;for(let j=0;j<2;j++){fx.beginPath();fx.ellipse(x,y,r*(1-j*.08),r*(1-j*.08)*.96,0,0,Math.PI*2);fx.strokeStyle=`rgba(195,125,255,${a*(j?.15:.25)})`;fx.lineWidth=j?8:16;fx.stroke();fx.strokeStyle=`rgba(248,224,255,${a*(j?.22:.72)})`;fx.lineWidth=j?1:2;fx.stroke();}glow(fx,x,y,s*.23,a*.38);}
 bolts=bolts.filter(b=>t-b.born<.76);for(const b of bolts){const age=t-b.born;const a=(1-smooth(.05,.76,age))*(.58+.42*rand(Math.floor(age*34)+b.seed))*strength;const all=[b.main,...b.branches];for(let j=0;j<all.length;j++){let pts=all[j],w=j? .55:1;pathLine(fx,pts);fx.lineJoin='round';fx.lineCap='round';fx.strokeStyle=`rgba(126,61,255,${a*.20})`;fx.lineWidth=16*w;fx.stroke();fx.strokeStyle=`rgba(175,96,255,${a*.48})`;fx.lineWidth=6*w;fx.stroke();fx.strokeStyle=`rgba(240,219,255,${a*.95})`;fx.lineWidth=1.7*w;fx.stroke();}const e=b.main[b.main.length-1];glow(fx,e[0],e[1],s*.10,a*.58);}
 fx.globalCompositeOperation='source-over';}
function updateFX(dt,now){fxTime+=dt;strikePower*=Math.exp(-dt*3.3);if(compare){rb.clearRect(0,0,viewW,viewH);fx.clearRect(0,0,viewW,viewH);return;}if(fieldLast<0||now-fieldLast>33){paintField(clock);fieldLast=now;}ribbons(clock);paintFX(fxTime);}
init();
