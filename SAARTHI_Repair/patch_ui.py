from pathlib import Path
import re, shutil, sys
root=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else Path(__file__).resolve().parent
html=root/'index.html'; live=root/'live.js'

def one(s,a,b):
    if s.count(a)!=1: raise ValueError('Expected one matching renderer anchor: '+a[:85])
    return s.replace(a,b,1)

def patch_html(s):
    if 'SAARTHI_CLEAN_UI_V1' in s: return s
    css='''
/* SAARTHI_CLEAN_UI_V1 */
body:not(.settings-open) header,body:not(.settings-open) .telemetry,body:not(.settings-open) .panel,body:not(.settings-open) .hint,body:not(.settings-open) #livePanel{display:none!important}
#cleanDock{position:fixed;bottom:max(18px,env(safe-area-inset-bottom));left:50%;transform:translateX(-50%);z-index:8;display:flex;align-items:center;gap:10px;white-space:nowrap;transition:opacity .25s}
#cleanDock button{font:11px/1.2 Segoe UI,sans-serif;letter-spacing:.12em;border-radius:24px;padding:11px 17px;background:#0d0819c9;border:1px solid #a681d658;color:#eee0ff;backdrop-filter:blur(10px)}
#cleanDock #cleanSettings{font-size:16px;padding:8px 13px;letter-spacing:0}
#cleanDock button[hidden]{display:none}#cleanDock button:disabled{opacity:.5;cursor:wait}
#cleanDock .privacy-indicator{display:none;color:#bcb0d1;font:10px Segoe UI,sans-serif;letter-spacing:.05em}
#cleanDock .privacy-indicator.active{display:inline-block}
body.settings-open #cleanDock{bottom:auto;top:12px;left:50%;}
#cleanError{position:fixed;z-index:9;bottom:70px;left:50%;transform:translateX(-50%);max-width:90vw;color:#ffd2e5;background:#170b20e8;border:1px solid #e68ca766;padding:10px 16px;border-radius:10px;font:12px/1.4 Segoe UI,sans-serif;text-align:center;white-space:normal}#cleanError[hidden]{display:none}
@media(max-width:650px){#cleanDock{gap:6px}#cleanDock button{padding:10px 12px}#cleanDock .privacy-indicator{font-size:9px}}
'''
    s=one(s,'</style>',css+'</style>')
    dock='''<div id="cleanDock" aria-label="Session controls"><button id="cleanStart">START SAMVAD</button><button id="cleanStop" hidden>STOP</button><span id="cleanPrivacy" class="privacy-indicator" role="status"></span><button id="cleanSettings" title="Settings (S)" aria-label="Open settings" aria-expanded="false">⚙</button></div><div id="cleanError" role="alert" hidden></div><script>
(()=>{const q=id=>document.getElementById(id);const start=q('cleanStart'),stop=q('cleanStop'),settings=q('cleanSettings'),error=q('cleanError');
function toggle(){const open=document.body.classList.toggle('settings-open');settings.setAttribute('aria-expanded',String(open));settings.setAttribute('aria-label',open?'Close settings':'Open settings');if(open)q('livePanel').open=true;}
start.onclick=()=>{if(!window.VOID){error.textContent='Initializing particles… try again shortly.';error.hidden=false;return;}if(!sessionStorage.getItem('saarthiConsent')){if(!confirm('Start AI conversation? Enabled microphone and camera streams are sent to Google Gemini. Use Settings to disable either.'))return;sessionStorage.setItem('saarthiConsent','yes');}q('connect').click();};stop.onclick=()=>q('disconnect').click();settings.onclick=toggle;
function sync(){const busy=q('connect').disabled,st=q('liveStatus').textContent;start.hidden=busy;stop.hidden=!busy;const stream=q('preview').srcObject;const cam=!!stream&&stream.getVideoTracks().some(t=>t.readyState==='live'&&t.enabled);const mic=!!window.SAARTHI_MEDIA?.mic;const badge=q('cleanPrivacy');badge.classList.toggle('active',cam||mic);badge.textContent=[cam?'CAM ON':'',mic?'MIC ON':''].filter(Boolean).join(' · ');if(!busy&&/error|failed|timed out|could not|unavailable/i.test(st)){error.textContent=st;error.hidden=false;}else if(busy)error.hidden=true;}
new MutationObserver(sync).observe(q('connect'),{attributes:true,attributeFilter:['disabled']});new MutationObserver(sync).observe(q('liveStatus'),{childList:true,subtree:true,characterData:true});setInterval(sync,500);sync();
addEventListener('keydown',e=>{if(e.target.matches('input,select,textarea,button')||e.repeat||e.ctrlKey||e.metaKey||e.altKey)return;if(e.key.toLowerCase()==='s')toggle();if(e.key.toLowerCase()==='f')q('full').click();if(e.key==='Escape'&&document.body.classList.contains('settings-open'))toggle();});})();
</script>'''
    s=one(s,'</body>',dock+'</body>')
    s=one(s,'uniform vec4 uAudio;', 'uniform vec4 uAudio; uniform vec3 uSpeech;')
    s=one(s,' } else {\n   // Orbiting stellar dust', ' } else if(kind<4.5){\n   // Orbiting stellar dust')
    s=one(s,' float perspective=1.0/(1.0-p.z*0.16);', ''' if(kind>4.5){
   // A white, head-locked vocal energy filament from forehead to chin.
   float v=aPos.x; float lane=aPos.y; float seed=aPos.z;
   float amp=uSpeech.x, low=uSpeech.y, high=uSpeech.z;
   float env=pow(max(0.0,sin(v*3.14159265)),0.65);
   float rhythm=sin(v*36.0-t*(9.0+high*8.0))+0.35*sin(v*75.0+t*14.0+seed*1.3);
   float width=(0.002+amp*(0.012+0.018*high))*env;
   float bend=amp*env*(0.009*sin(v*21.0-t*9.0)+0.003*rhythm);
   float strand=lane*width*(0.55+0.45*sin(t*6.0+seed*15.0));
   p=vec3(bend+strand, mix(.87,.225,v)+amp*env*.002*sin(t*12.0+seed*9.0), .205);
   // Outer dust spreads near the lower face, only during audible speech.
   if(abs(lane)>1.0){float spread=pow(v,2.1)*amp*(.012+.028*high);p.x+=sign(lane)*spread*seed;p.y-=spread*.25*seed;}
   float rx=uLook.y*.12,ry=uLook.x*.27,cy=cos(ry),sy=sin(ry),cx=cos(rx),sx=sin(rx);
   p=vec3(cy*p.x+sy*p.z,p.y,-sy*p.x+cy*p.z);p=vec3(p.x,cx*p.y-sx*p.z,sx*p.y+cx*p.z);
   energy=amp;
   tw=0.75+0.25*sin(v*42.0-t*11.0+seed*4.0);
 }
 float perspective=1.0/(1.0-p.z*0.16);''')
    s=one(s,' vHalo=kind<0.5 ? 1.0 : 0.5;', ''' if(kind>4.5){
   float amp=uSpeech.x;float fade=smoothstep(.012,.10,amp)*smoothstep(.88,1.0,uAssemble);
   float v=aPos.x;float edge=smoothstep(0.0,.045,v)*(1.0-smoothstep(.94,1.0,v));
   float outer=abs(aPos.y)>1.0?.24:1.0;
   gl_PointSize=clamp((1.05+amp*1.8+aMeta.x*.9)*uDpr,1.0,7.0);
   vColor=vec3(1.0,1.0,1.0)*(0.72+amp*1.15+uSpeech.y*.23);
   vAlpha=fade*edge*outer*tw*(.14+.28*amp);
 }
 vHalo=kind<0.5 ? 1.0 : 0.5;''')
    s=one(s,"'uEnergy','uAudio']","'uEnergy','uAudio','uSpeech']")
    s=one(s,'let liveAudio=[0,0,0,0];','let speechAudio=[0,0,0];let liveAudio=[0,0,0,0];')
    s=one(s,'cn=1600;total=n+bn+sn+rn+cn;','cn=1600,vn=3600;total=n+bn+sn+rn+cn+vn;')
    s=one(s,'gl.bindBuffer(gl.ARRAY_BUFFER,buf);gl.bufferData(gl.ARRAY_BUFFER,a,gl.STATIC_DRAW);','''for(let j=0;j<vn;j++){let v=random(),lane=(random()-.5)*2,seed=random();if(j%5===0)lane=(lane<0?-1:1)*(1+random());put(v,lane,seed,1,1,1,random(),5);}
gl.bindBuffer(gl.ARRAY_BUFFER,buf);gl.bufferData(gl.ARRAY_BUFFER,a,gl.STATIC_DRAW);''')
    s=one(s,'gl.uniform4fv(uniforms.uAudio,liveAudio);','gl.uniform4fv(uniforms.uAudio,liveAudio);gl.uniform3fv(uniforms.uSpeech,speechAudio);')
    s=one(s,'setAudio:(r,b,h,on)=>','setSpeech:(r,b,h)=>{speechAudio=[r,b,h].map(x=>Math.max(0,Math.min(1,Number(x)||0)));},setAudio:(r,b,h,on)=>')
    return s

def patch_live(s):
    if 'SAARTHI_CLEAN_UI_V1' in s: return s
    s=one(s,"const frameCanvas=document.createElement('canvas');", "// SAARTHI_CLEAN_UI_V1\nwindow.SAARTHI_MEDIA={get mic(){return !!mic&&micEnabled&&mic.getAudioTracks().some(t=>t.readyState==='live'&&t.enabled)}};\nconst frameCanvas=document.createElement('canvas');")
    s=one(s,'window.VOID.setAudio?.(0,0,0,false);','speechEnvelope=0;window.VOID.setSpeech?.(0,0,0);window.VOID.setAudio?.(0,0,0,false);')
    s=one(s,'amplitude=0,bass=0,treble=0;','amplitude=0,bass=0,treble=0,speechEnvelope=0;')
    s=one(s,'window.VOID.setAudio(amplitude,bass,treble,true);','''window.VOID.setAudio(amplitude,bass,treble,true);
// Drive white face light exclusively from actual speaker output, not microphone or demo modes.
let speechTarget=playing?Math.min(1,Math.max(0,rms-.006)*8.5):0;
speechEnvelope+=(speechTarget-speechEnvelope)*(speechTarget>speechEnvelope?.62:.24);
if(!playing&&speechEnvelope<.012)speechEnvelope=0;
window.VOID.setSpeech?.(speechEnvelope,playing?lo:0,playing?hi:0);''')
    return s

try:
    if not html.is_file() or not live.is_file(): raise ValueError('Place these patch files in the SAARTHI folder containing index.html and live.js.')
    original_html=html.read_text(encoding='utf-8-sig'); original_live=live.read_text(encoding='utf-8-sig')
    new_html=patch_html(original_html);new_live=patch_live(original_live)
    for path,old,new in [(html,original_html,new_html),(live,original_live,new_live)]:
        if old!=new:
            backup=path.with_suffix(path.suffix+'.before-clean-ui')
            if not backup.exists(): shutil.copy2(path,backup)
            path.write_text(new,encoding='utf-8')
    print('PASS: Clean interface and voice-reactive white face particles installed.')
    print('Your API key, system prompt, backend, and assets were not changed.')
except Exception as exc:
    print('PATCH NOT APPLIED:',exc);sys.exit(1)
