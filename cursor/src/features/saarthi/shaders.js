// WebGL shaders adapted from the supplied SAARTHI_Repair visual.
export const particleVertex = `#version 300 es
precision highp float;
in vec3 aPos; in vec3 aColor; in vec2 aMeta;
uniform float uTime,uAssemble,uPulse,uDpr,uDensity; uniform vec2 uScale,uLook,uPointer; uniform float uHover; uniform vec3 uModes; uniform float uEnergy; uniform float uAudio; uniform float uSpeech;
out vec3 vColor; out float vAlpha;
void main(){
 float s=aMeta.x, kind=aMeta.y, t=uTime; vec3 p=aPos;
 float wave=sin(p.y*12.0-t*1.7+p.x*3.5+s*2.0);
 float tw=0.83+0.17*sin(t*(0.6+s*1.3)+s*38.0);
 float energy=0.0;
 float formationAlpha=1.0; float formationSpark=0.0;
 float listen=uModes.x, think=uModes.y, speak=uModes.z;
 float power=uEnergy; float head=smoothstep(0.20,0.38,p.y)* (1.0-smoothstep(.29,.42,abs(p.x)));
 float breath=0.5+0.5*sin(t*1.25);
 float voice=uAudio;
 if(kind<0.5){
   float breathing=sin(t*1.22)*(0.010+0.009*speak*power); p.x*=1.0+breathing; p.y+=breathing*0.65;
   p.x+=0.0019*wave+sin(t*0.8+s*48.0)*0.0018;
   p.y+=0.0024*sin(t*1.15+p.x*13.0+s*5.0);
   p.z+=0.004*sin(t*1.3+s*19.0);
   float dist=length(vec2(p.x,p.y+0.23));
   float pulseDist=(dist-uPulse*1.5)*8.0; energy=exp(-pulseDist*pulseDist)*sin(uPulse*3.14159)*1.3;
   p.xy+=normalize(vec2(p.x,p.y+0.23)+vec2(0.0001))*energy*0.052;
   float flow=pow(0.5+0.5*sin(p.y*17.0+abs(p.x)*5.0-t*2.8),5.0);
   float ripple=pow(0.5+0.5*sin(dist*22.0-t*5.0),7.0);
   float neural=pow(0.5+0.5*sin(p.y*38.0+p.x*24.0-t*7.0+s*2.0),8.0);
   float core=exp(-dot(vec2(p.x,p.y+0.23),vec2(p.x,p.y+0.23))*28.0);
   float faceDistance=(p.y-.34)*7.0;
   float lowerFace=head*exp(-faceDistance*faceDistance);
   energy+=0.17*flow+power*(listen*ripple*.82*(.10+.90*voice)+think*head*neural*1.55+speak*voice*(core*1.45+lowerFace*1.2));
   p.xy+=normalize(vec2(p.x,p.y+0.23)+vec2(.0001))*power*(listen*ripple*.014+speak*core*voice*.025);
   p.x+=think*head*sin(t*8.0+s*60.0)*.005*power;
   p.z+=power*(listen*ripple*.012+speak*lowerFace*voice*.04+think*head*neural*.025);
   // SAARTHI_STARTUP_V2: a moving front, sparse dust and individual arrival.
   float xNorm=clamp((aPos.x+1.04)/2.08,0.0,1.0);
   float arrival=0.10+0.70*xNorm+0.025*sin(aPos.y*11.0)+0.025*(s-.5);
   float local=uAssemble-arrival;
   float settled=smoothstep(-.025,.095,local);
   float frontDistance=(local-.01)*19.0;
   float front=exp(-frontDistance*frontDistance);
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
   float rx=uLook.y*0.12*viewReady, ry=uLook.x*0.27*viewReady; float cy=cos(ry),sy=sin(ry),cx=cos(rx),sx=sin(rx);
   p=vec3(cy*p.x+sy*p.z,p.y,-sy*p.x+cy*p.z);
   p=vec3(p.x,cx*p.y-sx*p.z,sx*p.y+cx*p.z);
 } else if(kind<1.5){
   p.x+=sin(t*0.27+p.y*4.0+s*4.0)*0.009; p.y+=cos(t*0.26+p.x*3.0+s*8.0)*0.009;
   p.xy+=uLook*0.023; tw*=0.7+0.3*sin(t*0.38+s*19.0); formationAlpha=smoothstep(.83,1.0,uAssemble);
 } else if(kind<2.5){p.xy+=uLook*0.018; tw*=0.62+0.38*sin(t*0.6+s*29.0); formationAlpha=smoothstep(.80,1.0,uAssemble);}
 else if(kind<3.5){
   // Orbit: each point retains its own phase, radius and plane.
   float a=aPos.x+t*(0.38+think*power*.8); float rad=aPos.y*(1.0+listen*power*.06*sin(t*3.0));
   float tilt=.28+.09*sin(t*.45); float x=cos(a)*rad, y=sin(a)*rad*.29;
   p=vec3(x*cos(tilt)-y*sin(tilt),.56+x*sin(tilt)+y*cos(tilt),sin(a)*rad*.53);
   p.xy+=uLook*.035; float tail=pow(.5+.5*sin(a*2.0-t*1.8),5.0);
   energy=tail*(.65+think*.85*power)+speak*voice*.45*power;
   formationAlpha=smoothstep(.78,.99,uAssemble);
 } else if(kind<4.5){
   // Orbiting stellar dust and a compact breathing chest core.
   float a=aPos.x+t*(.55+think*.65);float rad=aPos.y*(.88+.12*sin(t*1.8+s*8.0));
   p=vec3(cos(a)*rad,-.23+sin(a)*rad,sin(a*2.0)*.08);
   energy=(.35+breath*.45+speak*voice*power*1.4);formationAlpha=smoothstep(.03,.20,uAssemble);
 }
 if(kind>4.5){
   // A white, head-locked vocal energy filament from forehead to chin.
   float v=aPos.x; float lane=aPos.y; float seed=aPos.z;
   float amp=uSpeech;
   float env=pow(max(0.0,sin(v*3.14159265)),0.65);
   float rhythm=sin(v*36.0-t*9.0)+0.35*sin(v*75.0+t*14.0+seed*1.3);
   float width=(0.002+amp*0.021)*env;
   float bend=amp*env*(0.009*sin(v*21.0-t*9.0)+0.003*rhythm);
   float strand=lane*width*(0.55+0.45*sin(t*6.0+seed*15.0));
   p=vec3(bend+strand, mix(.87,.225,v)+amp*env*.002*sin(t*12.0+seed*9.0), .205);
   // Outer dust spreads near the lower face, only during audible speech.
   if(abs(lane)>1.0){float spread=pow(v,2.1)*amp*.026;p.x+=sign(lane)*spread*seed;p.y-=spread*.25*seed;}
   float rx=uLook.y*.12,ry=uLook.x*.27,cy=cos(ry),sy=sin(ry),cx=cos(rx),sx=sin(rx);
   p=vec3(cy*p.x+sy*p.z,p.y,-sy*p.x+cy*p.z);p=vec3(p.x,cx*p.y-sx*p.z,sx*p.y+cx*p.z);
   energy=amp;
   tw=0.75+0.25*sin(v*42.0-t*11.0+seed*4.0);
 }
 float perspective=1.0/(1.0-p.z*0.16); vec2 screen=p.xy*perspective*uScale;
 if(kind<0.5 && uHover>0.0 && uAssemble>=.999){vec2 d=(screen-uPointer)/uScale; float repel=exp(-dot(d,d)*65.0)*0.026*uHover; screen+=normalize(d+vec2(0.0001))*repel*uScale;}
 gl_Position=vec4(screen,0.0,1.0);
 float lum=max(aColor.r,max(aColor.g,aColor.b));
 float sz=kind<0.5 ? (0.86+0.8*pow(lum,0.65))*uDensity : (kind<1.5 ? 1.15+lum*0.7 : 0.8+s*1.6); if(kind>2.5)sz*=1.1+energy*.25;
 gl_PointSize=clamp(sz*uDpr,1.0,7.0);
 vColor=aColor*(1.0+energy*1.1); if(kind<.5) vColor=mix(vColor,vec3(.75,.46,1.0)*(1.0+energy),clamp(energy*.19,0.0,.4));
 vAlpha=tw*formationAlpha*(kind<0.5 ? (0.75+energy*0.3) : (kind<1.5 ? 0.48 : 0.7));
 if(kind>4.5){
   float amp=uSpeech;float fade=smoothstep(.012,.10,amp)*smoothstep(.88,1.0,uAssemble);
   float v=aPos.x;float edge=smoothstep(0.0,.045,v)*(1.0-smoothstep(.94,1.0,v));
   float outer=abs(aPos.y)>1.0?.24:1.0;
   gl_PointSize=clamp((1.05+amp*1.8+aMeta.x*.9)*uDpr,1.0,7.0);
   vColor=vec3(1.0,1.0,1.0)*(0.72+amp*1.15);
   vAlpha=fade*edge*outer*tw*(.14+.28*amp);
 }
}`;

export const particleFragment = `#version 300 es
precision highp float;
in vec3 vColor; in float vAlpha; uniform float uGlow; out vec4 outColor;
void main(){vec2 q=gl_PointCoord*2.0-1.0; float r=dot(q,q); if(r>1.0)discard; float core=exp(-r*4.5); float edge=1.0-smoothstep(0.6,1.0,r); float a=(core*0.85+0.15*edge)*vAlpha*edge; outColor=vec4(vColor*(0.75+0.25*uGlow),a);}`;

export const bloomVertex = `#version 300 es
precision highp float; out vec2 uv; void main(){vec2 p=vec2((gl_VertexID<<1)&2,gl_VertexID&2);uv=p;gl_Position=vec4(p*2.0-1.0,0,1);}`;

export const bloomFragment = `#version 300 es
precision highp float; in vec2 uv; uniform sampler2D tex; uniform vec2 px; uniform float glow; uniform float formation; out vec4 color;
void main(){vec3 c=texture(tex,uv).rgb;vec3 b=vec3(0);for(int j=0;j<8;j++){float a=float(j)*0.785398;vec2 d=vec2(cos(a),sin(a))*px;b+=texture(tex,uv+d*4.0).rgb*0.08;b+=texture(tex,uv+d*10.0).rgb*0.045;}vec2 p=uv-0.5;float vign=1.0-smoothstep(.2,.76,length(p));vec3 bg=vec3(.013,.007,.032)+vec3(.025,.008,.05)*vign;vec3 rgb=c+b*glow*0.85+bg*smoothstep(.72,1.0,formation); color=vec4(1.0-exp(-rgb*1.13),1.0);}`;
