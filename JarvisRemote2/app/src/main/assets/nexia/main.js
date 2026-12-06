'use strict';
const $=id=>document.getElementById(id), canvas=$('screen'), names=['IDLE','LISTENING','THINKING','SPEAKING'];
const embedded=JSON.parse($('embedded').textContent), path=name=>embedded[name]||`assets/${name}.png`;
const VS=`#version 300 es
precision highp float; precision highp int;
uniform vec2 uSize,uFit; uniform int uStep,uCols,uDirect; uniform float uGap,uAssembly; uniform sampler2D uMask; uniform float uTime,uAlive,uMotion; uniform vec2 uLook;
out vec2 vUV; out float vAlpha,vSpark;
float hash(float n){return fract(sin(n*12.9898+78.233)*43758.5453);}
void main(){
  vec2 corner=vec2(0);int v=gl_VertexID;
  if(v==1||v==2||v==4)corner.x=1.;if(v==2||v==4||v==5)corner.y=1.;
  int id=gl_InstanceID;vec2 lo,hi;
  if(uDirect==1){lo=vec2(0);hi=vec2(1);}else{lo=vec2(id%uCols,id/uCols)*float(uStep)/uSize;hi=min(lo+float(uStep)/uSize,vec2(1));}
  vec2 c=(lo+hi)*.5;vUV=mix(lo,hi,corner); vec2 pos=mix(vUV,c,uGap);vAlpha=1.;vSpark=0.;
  if(uDirect==0 && uAssembly<.99999){
    float body=texture(uMask,c).r;
    float seed=float(id);float r=hash(seed+13.),r2=hash(seed+87.),r3=hash(seed+121.);
    float delay=clamp(length((c-vec2(.507,.685))*vec2(.8,.68))*.36+r*.17,0.,.37);
    float q=smoothstep(delay,delay+.60,uAssembly);
    float angle=r2*6.2831853+uAssembly*16.0+r3*3.;
    float rad=(.025+.39*r3)*sin(3.14159*clamp(uAssembly*.90+.09,0.,1.));
    vec2 origin=vec2(.507,.685)+vec2(cos(angle)*rad,sin(angle)*rad*.46);
    vec2 target=mix(origin,c,q);
    pos=target+(pos-c)*mix(.55,1.,q);
    vAlpha=smoothstep(0.,.16,uAssembly)*smoothstep(.035,.50,body);vSpark=(1.-q)*.95;
  }
  // Whole-head rig. Skull, ears and upper hair share a coherent rotation.
  // The upper neck inherits a small fraction; lower neck, clavicles and shoulders are pinned.
  if(uDirect==0 && uAlive>.5){
    float life=smoothstep(.72,1.,uAssembly)*uMotion;
    vec2 rest=pos; float x=rest.x-.507, y=rest.y;
    float horizontal=1.-smoothstep(.156,.272,abs(x));
    float center=1.-smoothstep(.078,.156,abs(x));
    float endY=mix(.485,.565,center);
    float vertical=1.-smoothstep(.355,endY,y);
    float influence=horizontal*vertical;
    float depth=.018+.074*exp(-pow(x/.155,2.)-pow((y-.225)/.20,2.));
    float yaw=clamp(uLook.x*.31*life,-.39,.39);
    float pitch=clamp(uLook.y*.20*life,-.25,.25);
    float aspect=uSize.x/uSize.y;
    float px=x*aspect,py=y-.365;
    vec2 offset=vec2(((cos(yaw)-1.)*px+sin(yaw)*depth)/aspect,
      (cos(pitch)-1.)*py+sin(pitch)*depth);
    // A very small coherent skull translation also moves hair at the top.
    offset+=vec2(sin(yaw)*.028,sin(pitch)*.019);
    pos+=offset*influence;
  }
  if(uDirect==0&&uAlive>.5){
    // Adjacent patches must displace their shared vertices identically.
    float torso=smoothstep(.47,.66,vUV.y)*(1.-smoothstep(.82,.98,vUV.y));
    float inhale=sin(uTime*.94)*torso*smoothstep(.99,1.,uAssembly);
    pos.x+=(vUV.x-.507)*inhale*.022;
    pos.y-=inhale*.003;
  }
  gl_Position=vec4((pos.x*2.-1.)*uFit.x,(1.-pos.y*2.)*uFit.y,0.,1.);
}`;
const FS=`#version 300 es
precision highp float; precision highp sampler2DArray;
uniform sampler2DArray uStates;uniform sampler2D uBackground;uniform vec2 uSize;uniform int uFrom,uTo,uBackgroundPass,uSpeechBase;uniform float uTransition,uAssembly,uTime,uAlive,uEnergy; uniform sampler2D uFlow,uGlow,uMask,uFilaments; uniform float uIsolate,uStrike,uBeam,uBeamSpeed; uniform sampler2D uFaceTrace; uniform float uSpeechLevel; uniform vec2 uLook;
in vec2 vUV;in float vAlpha,vSpark;out vec4 outColor;
void main(){
 if(uBackgroundPass==1){outColor=vec4(texture(uBackground,vUV).rgb,1.);return;}
 vec2 uv=vUV;
 if(uAlive>.5){
   vec2 g=(uv-vec2(.509,.685))*vec2(uSize.x/uSize.y,1.);
   mat2 tilt=mat2(.89,.456,-.456,.89);g=tilt*g;g/=vec2(.125,.058);
   float gr=length(g);float spin=(.53*sin(uTime*.72)+.12*sin(uTime*1.4))*(1.-smoothstep(.36,1.0,gr));
   g=mat2(cos(spin),sin(spin),-sin(spin),cos(spin))*g;
   g=transpose(tilt)*(g*vec2(.125,.058));
   if(gr<1.)uv=vec2(.509,.685)+g/vec2(uSize.x/uSize.y,1.);
 }
 float d=length((vUV-vec2(.507,.29))*vec2(1.3333,1.));
 float front=mix(-.10,1.23,uTransition);float mixv=1.-smoothstep(front-.055,front+.055,d);
 if(uTransition>=.9999)mixv=1.;if(uTransition<=.0001)mixv=0.;
 // Speech-only energy, traced on the two original magenta facial lines.
 float speech=mix(uFrom==3?1.:0.,uTo==3?1.:0.,mixv)*smoothstep(.60,.98,uAssembly)*step(.5,uAlive);
 float syllable=.42+.30*pow(.5+.5*sin(uTime*5.4),2.)+.18*pow(.5+.5*sin(uTime*8.1+.8),3.);
 float voice=uSpeechLevel<0.?syllable:clamp(uSpeechLevel,0.,1.);
 vec3 facial=texture(uFaceTrace,vUV).rgb;
 float local=smoothstep(.025,.60,facial.b);
 float sideSign=facial.g<.5?-1.:1.;
 float wobble=sin(facial.r*8.0-uTime*3.2+facial.g*.5)*sideSign;
 vec2 faceUV=vUV+vec2(wobble*5.0, sin(facial.r*7.0-uTime*2.8)*2.1)/uSize*local*speech*(.28+.72*voice);
 // Keep the chest-galaxy deformation and everything outside the face untouched.
 uv+=faceUV-vUV;
 // The speaking plate changes the entire body. Preserve the current base artwork
 // during speech and apply the audio-driven motion with the face trace only.
 int baseFrom=uFrom==3?uSpeechBase:uFrom,baseTo=uTo==3?uSpeechBase:uTo;
 vec3 a=texture(uStates,vec3(uv,float(baseFrom))).rgb;vec3 b=texture(uStates,vec3(uv,float(baseTo))).rgb;

 vec3 col=mix(a,b,mixv);float pulse=exp(-pow(abs(d-front)/.025,2.))*sin(uTransition*3.14159265);
 if(baseFrom!=baseTo) col+=vec3(.08,.14,.30)*pulse*max(max(col.r,col.g),col.b);
 col+=vec3(.14,.30,.72)*vSpark*max(max(col.r,col.g),col.b);
 if(uAlive>.5){
   float t=uTime; vec3 flow=texture(uFlow,vUV).rgb;vec3 halo=texture(uGlow,vUV).rgb;
   float phase=atan(flow.g*2.-1.,flow.r*2.-1.);
   float along=.5+.5*cos(phase-t*4.5);
   float filaments=pow(along,5.);
   float wave=.5+.5*sin(vUV.y*38.+sin(vUV.x*26.)*1.9-t*3.5);
   float flowPulse=mix(wave,filaments,flow.b*.88);
   float sparkle=pow(.5+.5*sin(vUV.y*257.+sin(vUV.x*190.)*5.+t*5.3),14.);
   float peak=max(max(col.r,col.g),col.b);
   float detail=smoothstep(.12,.74,peak);
   float breath=.5+.5*sin(t*1.65);
   float face=exp(-pow(abs(vUV.x-.5)/.102,2.)-pow(abs(vUV.y-.32)/.21,2.));
   float energy=uEnergy*smoothstep(.2,.95,uAssembly);
   vec3 trace=texture(uFilaments,vUV).rgb;
   float outlineMask=smoothstep(.015,.45,trace.b);
   float live=(.035+.34*flowPulse+.12*sparkle+.04*breath)*energy*outlineMask;
   vec3 tint=mix(vec3(.24,.48,1.),vec3(1.,.74,.43),smoothstep(.025,.28,col.r-col.b));
   // Animate both the high-frequency core and its soft surrounding light, retaining fine texture.
   col*=1.-(.12*energy)*(1.-flowPulse)*detail*outlineMask;
   col+=tint*live*detail*(1.-peak*.65)*(.48+.52*halo.b);
   col+=tint*(halo.r*.11+halo.g*.065)*energy*(.35+flowPulse*.85)*outlineMask;
   col+=vec3(.55,.25,.9)*uStrike*detail*.38;
   // Artwork-traced paths: R/G encode arc-length phase, B encodes distance to contour.
   // The opaque map is immune to browser alpha premultiplication. All packets follow
   // the actual curves, with independent phases and constant visual travel speed.
   float aPhase=atan(trace.g*2.-1.,trace.r*2.-1.);
   float carrier=.5+.5*cos(aPhase-t*uBeamSpeed);
   float packet=pow(carrier,10.0);
   float tail=pow(.5+.5*cos(aPhase-t*uBeamSpeed+.30),3.0);
   float beam=uBeam*smoothstep(.2,.95,uAssembly);
   float core=pow(trace.b,2.3);
   float haloWidth=pow(trace.b,.46);
   float hot=clamp(packet*core*beam*1.75,0.,1.);
   col=mix(col,vec3(1.,1.,1.),hot);
   col+=vec3(.48,.53,.92)*haloWidth*beam*(packet*.60+tail*.19);
   // Two flowing luminous packets travel from the temples toward the chin.
   // The texture moves with the same GPU patches as the head; no screen-space overlay.
   vec3 ft=texture(uFaceTrace,faceUV).rgb;
   float fp=fract(uTime*.53-ft.r+ft.g*.075);
   float packetDistance=min(fp,1.-fp);
   float fpacket=exp(-pow(packetDistance/.115,2.));
   float second=exp(-pow(abs(fp-.52)/.16,2.))*.43;
   float gate=speech*(.35+.65*voice);
   float faceCore=pow(ft.b,2.2);
   float spread=pow(ft.b,.58);
   float bright=clamp(gate*faceCore*(.15+.95*fpacket+.45*second),0.,.72);
   col=mix(col,vec3(.84,.22,1.),bright);
   col+=vec3(.44,.08,.82)*spread*gate*(.10+.40*fpacket+.25*second);
   // Modest directional facial shading reinforces the depth illusion as the head turns.
   col*=1.-face*max(0.,-(vUV.x-.5)*uLook.x*3.0)*.24;
 }
 // Suppress nearly black travelling tiles so they look like light rather than opaque confetti.
 float alpha=vAlpha;if(vSpark>.001)alpha*=mix(smoothstep(.015,.15,max(max(col.r,col.g),col.b)),1.,1.-vSpark);
 float mask=texture(uMask,vUV).r;
 if(uIsolate>.5){alpha*=mask; if(vSpark>.001)alpha*=smoothstep(.035,.28,max(max(col.r,col.g),col.b));}
 outColor=vec4(clamp(col,0.,1.),alpha);
}`;
let gl,program,loc={},textures={},W=0,H=0,ready=false,compare=false,step=3,cols=0,count=0,from=0,to=0,queued=null,transition=1,assembly=0,speed=1,last=0,dirty=true,frames=0,statTime=0;
let speechLevel=-1, speechTarget=-1;
let speechBase=0;
let raf=0,clock=0,lookX=0,lookY=0,targetX=0,targetY=0,follow=true,alive=true;
const pointer=e=>{const r=canvas.getBoundingClientRect();targetX=Math.max(-1,Math.min(1,(e.clientX-r.left-r.width/2)/(r.width*.44)));targetY=Math.max(-1,Math.min(1,(e.clientY-r.top-r.height*.285)/(r.height*.53)));};
canvas.addEventListener('pointermove',pointer);canvas.addEventListener('pointerdown',e=>{pointer(e); strikeAt(e.clientX,e.clientY);});canvas.addEventListener('pointerleave',()=>{targetX=0;targetY=0;});canvas.addEventListener('pointercancel',()=>{targetX=0;targetY=0;});canvas.addEventListener('pointerup',e=>{if(e.pointerType==='touch'){targetX=0;targetY=0;}});
window.addEventListener('blur',()=>{targetX=0;targetY=0;});
function load(name){return new Promise((resolve,reject)=>{const im=new Image();im.onload=()=>resolve(im);im.onerror=()=>reject(Error(`Cannot load ${name} artwork`));im.src=path(name);});}
function shader(type,source){const s=gl.createShader(type);gl.shaderSource(s,source);gl.compileShader(s);if(!gl.getShaderParameter(s,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(s));return s;}
function createProgram(){const p=gl.createProgram();const v=shader(gl.VERTEX_SHADER,VS),f=shader(gl.FRAGMENT_SHADER,FS);gl.attachShader(p,v);gl.attachShader(p,f);gl.linkProgram(p);if(!gl.getProgramParameter(p,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(p));gl.deleteShader(v);gl.deleteShader(f);return p;}
function tex2D(im,unit){gl.activeTexture(gl.TEXTURE0+unit);const t=gl.createTexture();gl.bindTexture(gl.TEXTURE_2D,t);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.LINEAR);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE);gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,im);return t;}
const i=(n,v)=>gl.uniform1i(loc[n],v), f=(n,v)=>gl.uniform1f(loc[n],v), v2=(n,a,b)=>gl.uniform2f(loc[n],a,b);
function density(){step=+$('quality').value;cols=Math.ceil(W/step);count=cols*Math.ceil(H/step);dirty=true;updateStats();}
function updateStats(fps){$('stats').textContent=`${count.toLocaleString()} GPU PATCHES · ${W}×${H}${fps===undefined?'':` · ${fps} FPS`}`;}
const embeddedVesper = new URLSearchParams(location.search).has('embedded');
function resize(){const dpr=Math.min(devicePixelRatio||1,embeddedVesper?1:1.75);canvas.width=Math.max(1,Math.round(canvas.clientWidth*dpr));canvas.height=Math.max(1,Math.round(canvas.clientHeight*dpr));dirty=true;}
function drawLayer(direct,background,src,dst,progress,formation,gap){i('uDirect',direct?1:0);i('uBackgroundPass',background?1:0);i('uFrom',src);i('uTo',dst);i('uSpeechBase',speechBase);f('uTransition',progress);f('uAssembly',formation);f('uGap',gap);gl.drawArraysInstanced(gl.TRIANGLES,0,6,direct?1:count);}
function draw(){
 const cw=canvas.width,ch=canvas.height,ratio=W/H,screen=cw/ch;
 gl.viewport(0,0,cw,ch);gl.disable(gl.SCISSOR_TEST);gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT);gl.useProgram(program);
 v2('uFit',Math.min(1,ratio/screen),Math.min(1,screen/ratio));v2('uSize',W,H);i('uStep',step);i('uCols',cols);
 const gap=+$('gap').value/100; f('uIsolate',1); f('uStrike',strikePower); f('uTime',clock);f('uAlive',alive&&!compare?1:0);f('uEnergy',+$('energy').value/100);f('uBeam',+$('beam').value/100);f('uBeamSpeed',+$('beamSpeed').value/100);f('uSpeechLevel',speechLevel);f('uMotion',compare?0:+$('motion').value/100);v2('uLook',compare?0:lookX,compare?0:lookY);
 if(compare){const fraction=+$('divider').value/100,cut=Math.round(cw*fraction);gl.enable(gl.SCISSOR_TEST);gl.scissor(0,0,cut,ch);drawLayer(true,false,0,0,1,1,0);gl.scissor(cut,0,cw-cut,ch);drawLayer(false,false,0,0,1,1,gap);gl.disable(gl.SCISSOR_TEST);$('split').style.left=`${fraction*100}%`;}
 else{v2('uFit',Math.min(1,ratio/screen),Math.min(1,screen/ratio)); if(assembly>.001)drawLayer(false,false,from,to,transition,assembly,gap);}
 
}
function requestFrame() { if (ready && !raf) raf=requestAnimationFrame(frame); }
function frame(now){raf=0;if(!ready)return;try{if (embeddedVesper && last && now-last<31) { requestFrame(); return; } const elapsed=last?Math.max(0,(now-last)/1000):0;const dt=Math.min(elapsed,.25);last=now;let moving=false; if(speechTarget<0){speechLevel=-1;}else{if(speechLevel<0)speechLevel=0;speechLevel+=(speechTarget-speechLevel)*(1-Math.exp(-dt*15));}
 if(!compare){if(alive)clock+=dt*speed;const k=1-Math.exp(-dt*8.5);lookX+=((follow?targetX:0)-lookX)*k;lookY+=((follow?targetY:0)-lookY)*k;moving=alive||Math.abs(lookX)+Math.abs(lookY)>.001||Math.abs(targetX)+Math.abs(targetY)>.001;}
 if(!compare){if(bootTime<8){bootTime=Math.min(8,bootTime+elapsed*speed);assembly=Math.max(0,Math.min(1,(bootTime-2.05)/3.72)); if(bootTime>=5.75&&!ignited){ignited=true;ignite();}moving=true;}if(transition<1){transition=Math.min(1,transition+dt*speed/1.05);moving=true;if(transition===1){from=to;if(queued!==null){const q=queued;queued=null;setState(q);}}}}
 updateFX(dt,now); if(dirty||moving||strikePower>.001){draw();dirty=false;frames++;}
 if(!window.NexiaVoice.introStartedAt&&bootTime<8){
   window.NexiaVoice.introStartedAt=performance.timeOrigin+performance.now();
   window.dispatchEvent(new Event('nexia:intro-started'));
 }
 if(now-statTime>1000){updateStats(moving?Math.round(frames*1000/(now-statTime)):undefined);frames=0;statTime=now;}
 $('introTitle').hidden=compare||bootTime>=8;$('introLabel').textContent=bootLabel();$('introProgress').value=bootTime;$('stateText').textContent=compare?'NEUTRAL FIDELITY COMPARISON':bootTime<8?bootLabel():transition<1?`${names[from]} → ${names[to]}`:names[to];requestFrame();
 }catch(e){fail(e);}}
function setState(n){if(!ready)return;if(compare)toggleCompare(false);document.querySelectorAll('[data-state]').forEach(b=>b.setAttribute('aria-pressed',String(+b.dataset.state===n)));if(transition<1){queued=n===to?null:n;return;}if(n!==to){if(n===3)speechBase=to;from=to;to=n;transition=0;dirty=true;requestFrame();}}
function toggleCompare(v){compare=v;$('compare').setAttribute('aria-pressed',String(v));$('split').style.display=v?'block':'none';dirty=true;}
function fail(e){ready=false;cancelAnimationFrame(raf);console.error(e);$('status').hidden=false;$('status').textContent=`GPU preview unavailable: ${e.message||e}. Static artwork fallback only.`;$('fallback').src=path('idle');$('fallback').style.display='block';canvas.style.display='none';}
async function init(){try{gl=canvas.getContext('webgl2',{alpha:true,premultipliedAlpha:true,antialias:false,powerPreference:'high-performance',preserveDrawingBuffer:false});if(!gl)throw Error('WebGL 2 not available');canvas.addEventListener('webglcontextlost',e=>{e.preventDefault();fail(Error('GPU context lost; reload the page'));});
 const [modes,layers]=await Promise.all([
   Promise.all(['idle','listening','thinking'].map(load)),
   Promise.all(['mask','background','flow','glow','filaments','face-trace'].map(load)),
 ]);
 W=modes[0].width;H=modes[0].height;if([...modes,...layers].some(im=>im.width!==W||im.height!==H))throw Error('State image dimensions do not match');
 program=createProgram();gl.useProgram(program);for(const n of ['uSize','uFit','uStep','uCols','uDirect','uGap','uAssembly','uMask','uStates','uBackground','uFrom','uTo','uBackgroundPass','uTransition','uTime','uAlive','uMotion','uLook','uEnergy','uFlow','uGlow','uIsolate','uStrike','uFilaments','uBeam','uBeamSpeed','uFaceTrace','uSpeechLevel','uSpeechBase'])loc[n]=gl.getUniformLocation(program,n);
 gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL,false);gl.pixelStorei(gl.UNPACK_COLORSPACE_CONVERSION_WEBGL,gl.NONE);
 gl.activeTexture(gl.TEXTURE0);textures.states=gl.createTexture();gl.bindTexture(gl.TEXTURE_2D_ARRAY,textures.states);gl.texStorage3D(gl.TEXTURE_2D_ARRAY,1,gl.RGBA8,W,H,modes.length);
 for(let k=0;k<modes.length;k++)gl.texSubImage3D(gl.TEXTURE_2D_ARRAY,0,0,0,k,W,H,1,gl.RGBA,gl.UNSIGNED_BYTE,modes[k]);
 gl.texParameteri(gl.TEXTURE_2D_ARRAY,gl.TEXTURE_MIN_FILTER,gl.LINEAR);gl.texParameteri(gl.TEXTURE_2D_ARRAY,gl.TEXTURE_MAG_FILTER,gl.LINEAR);gl.texParameteri(gl.TEXTURE_2D_ARRAY,gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE);gl.texParameteri(gl.TEXTURE_2D_ARRAY,gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE);
 textures.mask=tex2D(layers[0],1);textures.background=tex2D(layers[1],2);i('uStates',0);i('uMask',1);i('uBackground',2);textures.flow=tex2D(layers[2],3);textures.glow=tex2D(layers[3],4);i('uFlow',3);i('uGlow',4);textures.filaments=tex2D(layers[4],5);i('uFilaments',5);textures.faceTrace=tex2D(layers[5],6);i('uFaceTrace',6);
 gl.bindVertexArray(gl.createVertexArray());gl.enable(gl.BLEND);gl.blendFuncSeparate(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA,gl.ONE,gl.ONE_MINUS_SRC_ALPHA);if(gl.getError()!==gl.NO_ERROR)throw Error('GPU texture initialization failed');
 initFX();ready=true;density();resize();
 if (embeddedVesper && new URLSearchParams(location.search).has('resume')) {
   bootTime=8;assembly=1;ignited=true;
 }

 if(Number.isFinite(window.__vesperState)){setState(window.__vesperState);speechTarget=window.__vesperLevel||0;}$('status').hidden=true;statTime=performance.now();requestFrame();
 }catch(e){fail(e);}}
 document.querySelectorAll('[data-state]').forEach(b=>b.addEventListener('click',()=>setState(+b.dataset.state)));
 $('replay').onclick=()=>{if(!ready)return;toggleCompare(false);assembly=0;bootTime=0;window.NexiaVoice.introStartedAt=0;last=performance.now();ignited=false;bolts=[];shockStart=-99;dirty=true;};$('speed').onclick=()=>{speed=speed===1?1.5:speed===1.5?2:speed===2?.5:1;$('speed').textContent=`Speed ${speed}×`;};$('compare').onclick=()=>{if(ready)toggleCompare(!compare);};$('quality').onchange=()=>{if(ready)density();};$('gap').oninput=$('divider').oninput=()=>dirty=true;
 $('full').onclick=async()=>{try{if(document.fullscreenElement)await document.exitFullscreen();else await document.documentElement.requestFullscreen();}catch(e){console.warn(e);}};window.addEventListener('resize',()=>{if(ready){resize();resizeFX();requestFrame();}});
 $('follow').onclick=()=>{follow=!follow;$('follow').setAttribute('aria-pressed',String(follow));$('follow').textContent=follow?'Follow on':'Follow off';dirty=true;};
 $('alive').onclick=()=>{alive=!alive;$('alive').setAttribute('aria-pressed',String(alive));$('alive').textContent=alive?'Live glow on':'Live glow off';dirty=true;};
 $('beamSpeed').oninput=$('beam').oninput=$('energy').oninput=$('motion').oninput=()=>dirty=true;
 $('skip').onclick=()=>{if(!ready)return;bootTime=8;assembly=1;ignited=true;bolts=[];shockStart=-99;strikePower=0;dirty=true;};


if (embeddedVesper) {
 $('quality').value = '6';
 document.body.classList.add('vesper-embedded');
 window.addEventListener('message', event => {
   const state = event.data?.state;
   if (event.source !== parent || event.origin !== location.origin ||
       event.data?.type !== 'vesper-state' || ![0, 1, 3].includes(state)) return;
   if (window.__vesperState !== state) {
     window.__vesperState = state;
     setState(state);
   }
 });
 window.addEventListener('nexia:intro-started', async () => {
   try {
     const AudioContext = window.AudioContext || window.webkitAudioContext;
     audioCtx ||= new AudioContext();
     await audioCtx.resume();
     soundOn = audioCtx.state === 'running';
   } catch (error) {
     console.warn('Nexia intro audio could not start', error);
   }
 }, { once: true });
}

// Optional integration hook: actual audio engine can supply normalized RMS 0..1.
window.NexiaVoice={setLevel(value){if(Number.isFinite(value)){speechTarget=Math.max(0,Math.min(1,value));}},useDemo(){speechTarget=-1;},setSpeaking(active){setState(active?3:0);},setState};

// Clean presentation shortcuts. Existing controls remain internal to preserve renderer behaviour.
window.addEventListener('keydown',e=>{
 if(e.repeat||e.ctrlKey||e.metaKey||e.altKey||e.target.matches('input,select,textarea,[contenteditable=true]'))return;
 const k=e.key.toLowerCase();
 if(k==='h'){document.body.classList.toggle('show-diagnostics');return;}
 const map={'1':0,'2':1,'3':2,'4':3};
 if(Object.hasOwn(map,k)){setState(map[k]);return;}
 const actions={r:'replay',s:'skip',f:'full',m:'sound',l:'zap'};
 if(Object.hasOwn(actions,k)&&ready){e.preventDefault();$(actions[k]).click();}
});

// Forward touches from the original native orb without replacing its tap/long-press actions.
window.vesperTouch=(x,y,strike,end)=>{if(!ready)return;if(end){targetX=0;targetY=0;return;} const e={clientX:x*innerWidth,clientY:y*innerHeight};pointer(e);if(strike)strikeAt(e.clientX,e.clientY);};
