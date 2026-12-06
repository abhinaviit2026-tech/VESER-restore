from pathlib import Path
import re, shutil, sys
ROOT=Path(__file__).resolve().parent
p=ROOT/'index.html'
MARK='SAARTHI_STARTUP_V2'

def patch(src):
    if MARK in src: return src
    def sub(pattern,repl):
        nonlocal src
        src,n=re.subn(pattern,lambda m: repl,src,count=1,flags=re.S)
        if n!=1: raise ValueError('Renderer differs from supported versions: '+pattern[:70])
    # Both previously shipped renderers use the same GPU attributes and uniform.
    if 'float formationAlpha=1.0;' not in src:
        sub(r'float energy=0\.0;', 'float energy=0.0;\n float formationAlpha=1.0; float formationSpark=0.0;')
    if 'Progressive left-to-right materialization' in src:
        pat=r'// Progressive left-to-right materialization.*?float rx=uLook\.y\*0\.12\*viewReady, ry=uLook\.x\*0\.27\*viewReady;'
    else:
        pat=r'float a=s\*250\.17; vec3 scatter=.*?float rx=uLook\.y\*0\.12, ry=uLook\.x\*0\.27;'
    sub(pat,'''// SAARTHI_STARTUP_V2: a moving front, sparse dust and individual arrival.
   float xNorm=clamp((aPos.x+1.04)/2.08,0.0,1.0);
   float arrival=0.10+0.70*xNorm+0.025*sin(aPos.y*11.0)+0.025*(s-.5);
   float local=uAssemble-arrival;
   float settled=smoothstep(-.025,.095,local);
   float front=exp(-pow((local-.01)*19.0,2.0));
   float drift=1.0-settled;
   float angle=s*251.17+t*(1.8+fract(s*17.3)*1.8);
   float radius=.025+pow(fract(s*91.7),1.5)*.17;
   p.x+=drift*(.07+cos(angle)*radius+front*.10);
   p.y+=drift*sin(angle)*radius*.90;
   p.z+=drift*sin(angle*1.8)*.18;
   // Only ~3% of unassembled points are visible: no ghost of the complete figure.
   float sparse=step(.97,fract(s*173.11));
   float dust=sparse*(.12+.22*front)*smoothstep(0.0,.06,uAssemble);
   formationAlpha=mix(dust,1.0,settled);
   formationSpark=front*settled*(1.0-smoothstep(.89,1.0,uAssemble));
   energy+=formationSpark*.75;
   float viewReady=smoothstep(.88,1.0,uAssemble);
   float rx=uLook.y*0.12*viewReady, ry=uLook.x*0.27*viewReady;''')
    # Suppress nebula, stars and orbit until the actual figure has materialized.
    sub(r'p\.xy\+=uLook\*0\.023; tw\*=0\.7\+0\.3\*sin\(t\*0\.38\+s\*19\.0\);[^\n]*', 'p.xy+=uLook*0.023; tw*=0.7+0.3*sin(t*0.38+s*19.0); formationAlpha=smoothstep(.83,1.0,uAssemble);')
    sub(r'else if\(kind<2\.5\)\{[^\n]*\}', 'else if(kind<2.5){p.xy+=uLook*0.018; tw*=0.62+0.38*sin(t*0.6+s*29.0); formationAlpha=smoothstep(.80,1.0,uAssemble);}')
    sub(r'(?:tw\*=uAssemble;|formationAlpha=smoothstep\(\.64,\.94,uAssemble\);)', 'formationAlpha=smoothstep(.78,.99,uAssemble);')
    sub(r'(?:tw\*=uAssemble;|formationAlpha=smoothstep\(\.06,\.32,uAssemble\);)', 'formationAlpha=smoothstep(.03,.20,uAssemble);')
    sub(r'vAlpha=tw\*.*?;\s*vHalo=', 'vAlpha=tw*formationAlpha*(kind<0.5 ? (0.75+energy*0.3) : (kind<1.5 ? 0.48 : 0.7));\n vHalo=')
    src=src.replace('&& uHover>0.0){','&& uHover>0.0 && uAssemble>=.999){')
    # Keep idle animation & all live controls. Use wall time for startup so lower FPS does not elongate it.
    sub(r'let dt=Math\.min\(\(now-last\)/1000,\.25\);last=now;', 'let realDt=Math.max(0,(now-last)/1000);let dt=Math.min(realDt,.25);last=now;')
    sub(r'assembly=Math\.max\(0,Math\.min\(1,assembly\+dt\*\(mode===\'shutdown\'\?-1/2\.2:1/[\d.]+\)\)\);', "assembly=Math.max(0,Math.min(1,assembly+realDt*(mode==='shutdown'?-1/2.2:1/4.3)));")
    # Avoid first frame jumping ahead after expensive initial asset loading or after replay.
    sub(r"if\(next==='startup'\)assembly=0;", "if(next==='startup'){assembly=0;last=performance.now();}")
    # Make startup distinguishable from old cached page.
    src=src.replace('INDEPENDENT LIVE LAB / 04','INDEPENDENT LIVE LAB / STARTUP V2')
    # Keep the display useful during live-triggered startup.
    src=src.replace("mode==='startup'?'MATERIALIZING / '+Math.round(a*100)+'%'", "mode==='startup'?'MATERIALIZING / '+Math.round(a*100)+'%'")
    src=src.replace("mode==='startup'&&assembly>=1", "mode==='startup'&&assembly>=1")
    # Post background fades with the figure rather than being visible from the first frame.
    sub(r'uniform float glow; out vec4 color;', 'uniform float glow; uniform float formation; out vec4 color;')
    sub(r'vec3 rgb=c\+b\*glow\*0\.85\+bg;', 'vec3 rgb=c+b*glow*0.85+bg*smoothstep(.72,1.0,formation);')
    sub(r"glow:gl.getUniformLocation\(post,'glow'\)\};", "glow:gl.getUniformLocation(post,'glow'),formation:gl.getUniformLocation(post,'formation')};")
    sub(r'gl.uniform1f\(postU.glow,glow\);gl.drawArrays', 'gl.uniform1f(postU.glow,glow);gl.uniform1f(postU.formation,a);gl.drawArrays')
    return src

if __name__=='__main__':
    try:
        if not p.is_file() or not (ROOT/'server.py').is_file(): raise ValueError('Copy both update files into your EXISTING SAARTHI folder beside index.html and server.py.')
        old=p.read_text(encoding='utf-8-sig'); new=patch(old)
        if new==old: print('Already installed. Restart server and refresh.'); sys.exit(0)
        backup=ROOT/'index.before-startup-v2.html'
        if not backup.exists(): shutil.copy2(p,backup)
        tmp=p.with_suffix('.startup.tmp'); tmp.write_text(new,encoding='utf-8'); tmp.replace(p)
        print('SUCCESS: STARTUP V2 installed. Backup:',backup.name)
        print('Only index.html modified. Restart START.bat, Ctrl+F5, click STARTUP.')
    except Exception as e:
        print('UPDATE NOT APPLIED:',e); sys.exit(1)
