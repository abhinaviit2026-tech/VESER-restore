// PCM16 mono, streaming anti-alias box averaging; works across 44.1/48 kHz inputs.
class Capture extends AudioWorkletProcessor {
  constructor(){super();this.phase=0;this.sum=0;this.weight=0;this.packet=new Int16Array(320);this.i=0;}
  process(inputs){const x=inputs[0]?.[0];if(!x)return true;const step=16000/sampleRate;
    for(let sample of x){let remaining=step;while(remaining>1e-9){let amount=Math.min(remaining,1-this.phase);this.sum+=sample*amount;this.weight+=amount;this.phase+=amount;remaining-=amount;if(this.phase>=1-1e-9){let y=Math.max(-1,Math.min(1,this.sum/this.weight));this.packet[this.i++]=y<0?y*32768:y*32767;this.phase=0;this.sum=0;this.weight=0;if(this.i===320){this.port.postMessage(this.packet.buffer,[this.packet.buffer]);this.packet=new Int16Array(320);this.i=0;}}}}
    return true;}
}registerProcessor('capture-pcm',Capture);
