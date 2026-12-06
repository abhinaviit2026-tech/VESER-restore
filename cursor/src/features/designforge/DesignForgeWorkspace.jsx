import { useEffect,useRef,useState } from 'react';
import Orb from '../../components/Orb.jsx';
import MagicRings from '../../components/MagicRings.jsx';
import SoftAurora from '../../components/SoftAurora.jsx';
import { request,subscribeEvents } from '../../vesperSocket.js';
import { decodeFile } from './designforgeApi.js';
import DesignForgeViewer, { moveModelView } from './DesignForgeViewer.jsx';
import './designforge.css';

const terminal=new Set(['completed','failed','cancelled']);
export default function DesignForgeWorkspace({initialJob,onClose}) {
 const [job,setJob]=useState(initialJob);const [modelUrl,setModelUrl]=useState(null);const [preview,setPreview]=useState(null);const [wire,setWire]=useState(false);const [rotate,setRotate]=useState(false);const [grid,setGrid]=useState(true);const [reset,setReset]=useState(0);const [edit,setEdit]=useState('');const [primary,setPrimary]=useState('#9b111e');const [accent,setAccent]=useState('#d4af37');const [emissive,setEmissive]=useState('#66ddff');const [assets,setAssets]=useState([]);
 const imageInput=useRef(); const [hands,setHands]=useState(false);
 const viewControls = useRef(null);
 const [handStatus, setHandStatus] = useState('Connecting to camera…');
 const moveView = change => {
   setRotate(false);
   moveModelView(viewControls.current, change);
 };
 const toggleHands = () => {
   if (!hands) {
     setRotate(false);
     setHandStatus('Connecting to camera…');
   }
   setHands(!hands);
 };
 useEffect(()=>{setJob(initialJob);setModelUrl(null);setPreview(null)},[initialJob.id]);
 useEffect(()=>{
   let active=true;
   const poll=async()=>{try{const r=await request('designforge_get',{job_id:job.id});if(active&&r.job)setJob(r.job)}catch{}}
   poll();
   const timer=setInterval(()=>{if(!terminal.has(job.state))poll()},1500);
   return()=>{active=false;clearInterval(timer)};
 },[job.id,job.state]);
 useEffect(()=>subscribeEvents(e=>{if(e.type==='designforge_progress'&&e.job_id===job.id){setJob(j=>({...j,state:e.state,progress:e.progress,message:e.message}));if(terminal.has(e.state))request('designforge_get',{job_id:job.id}).then(r=>setJob(r.job))}}),[job.id]);
 useEffect(()=>{if(job.state!=='completed'||modelUrl)return;Promise.all([request('designforge_file',{job_id:job.id,filename:'model.glb'}),request('designforge_file',{job_id:job.id,filename:'preview.png'}).catch(()=>null)]).then(([m,p])=>{setModelUrl(decodeFile(m,'model/gltf-binary'));if(p)setPreview(decodeFile(p,'image/png'))}).catch(()=>{})},[job,modelUrl]);
 useEffect(()=>()=>{if(modelUrl)URL.revokeObjectURL(modelUrl);if(preview)URL.revokeObjectURL(preview)},[modelUrl,preview]);
 const download=async name=>{const r=await request('designforge_file',{job_id:job.id,filename:name});const u=decodeFile(r);const a=document.createElement('a');a.href=u;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(u),1000)};
 const modify=async()=>{if(!edit.trim())return;const r=await request('designforge_modify',{job_id:job.id,instruction:edit});setModelUrl(null);setPreview(null);setJob(r.job);setEdit('')};
 const recolor=async()=>{const r=await request('designforge_recolor',{job_id:job.id,primary,accent,emissive});setModelUrl(null);setPreview(null);setJob(r.job)};
 const assemble=async()=>{const r=await request('designforge_assemble_suit',{job_id:job.id});setModelUrl(null);setPreview(null);setJob(r.job)};
 const retry=async()=>{const r=await request('designforge_create',{prompt:job.original_prompt,output_formats:job.model_spec?.output_formats,quality_preset:job.quality_preset||'high'});if(r.job){setModelUrl(null);setPreview(null);setJob(r.job)}};
 const searchAssets=async()=>{const r=await request('designforge_asset_search',{query:job.original_prompt});setAssets(r.results||[])};
 const reference=async file=>{if(!file)return;const reader=new FileReader();reader.onload=async()=>{const r=await request('designforge_create',{prompt:`Reconstruct this reference as a detailed hard-surface 3D asset: ${job.original_prompt}`,output_formats:['glb','blend','stl'],image_data:reader.result});if(r.job){setModelUrl(null);setPreview(null);setJob(r.job)}};reader.readAsDataURL(file)};
 return <div className="df"><div className={`df-orb df-orb--${job.state}`}>
   <div className="df-orb-aura"><SoftAurora speed={.6} scale={1.45} brightness={1.4} color1="#5227ff" color2="#e100ff" noiseFrequency={2.5} noiseAmplitude={1} bandHeight={.5} bandSpread={.6}/></div>
   <div className="df-orb-rings"><MagicRings ringCount={6} followMouse={false} clickBurst={false}/></div>
   <div className="df-orb-core"><Orb hue={265} forceHoverState={!terminal.has(job.state)} hoverIntensity={.65}/></div>
  </div>
  <header><div><span className="df-kicker">VESPER DESIGNFORGE</span><h1>{job.model_spec?.project_name||job.original_prompt}</h1></div><button onClick={onClose}>Close ×</button></header>
  <main><section className="df-stage">{modelUrl?<DesignForgeViewer url={modelUrl} wireframe={wire} rotate={rotate && !hands} grid={grid} resetKey={reset} jobId={job.id} hands={hands} onHandStatus={setHandStatus} controls={viewControls}/>:<div className="df-wait"><div className="df-blueprint">◇</div><h2>{job.state==='failed'?'Generation failed':job.state==='cancelled'?'Generation cancelled':'Forging geometry'}</h2><p>{job.errors?.at?.(-1)||job.message}</p><div className="df-progress"><i style={{width:`${job.progress}%`}}/></div><b>{job.progress}%</b>{terminal.has(job.state)&&job.state!=='completed'&&<button className="df-retry" onClick={retry}>Retry generation</button>}</div>}</section>
   <aside><span className={`df-status df-status--${job.state}`}>{job.state.replaceAll('_',' ')}</span>{job.provider&&<span className="df-provider">{job.provider==='hunyuan3d_remote'?'Kaggle T4 · Hunyuan3D-2':job.provider==='triposr'?'Local · TripoSR':job.provider.replaceAll('_',' ')}</span>}<h3>Creating</h3><p>{job.model_spec?.description||job.original_prompt}</p>{preview&&<img src={preview} alt="Rendered preview"/>}
    {modelUrl&&<>
      <div className="df-controls"><button onClick={()=>{setHands(false);setRotate(v=>!v)}}>Rotate</button><button onClick={()=>setReset(v=>v+1)}>Reset camera</button><button onClick={()=>setWire(v=>!v)}>Wireframe</button><button onClick={()=>setGrid(v=>!v)}>Grid</button><button onClick={()=>document.documentElement.requestFullscreen?.()}>Fullscreen</button></div>
      <fieldset className="df-hand-controls">
        <legend>Hand control</legend>
        <button type="button" aria-pressed={hands} onClick={toggleHands}>Camera gestures</button>
        {hands&&<>
          <small role="status">{handStatus}</small>
          <small>Pinch your thumb and index finger. Move left or right to rotate, up to zoom in, or down to zoom out. Release to stop.</small>
        </>}
        <div className="df-hand-actions">
          <button type="button" onClick={()=>moveView({zoom:0.8})}>Zoom in</button>
          <button type="button" onClick={()=>moveView({zoom:1.25})}>Zoom out</button>
          <button type="button" onClick={()=>moveView({yaw:Math.PI/12})}>Rotate left</button>
          <button type="button" onClick={()=>moveView({yaw:-Math.PI/12})}>Rotate right</button>
        </div>
      </fieldset>
    </>}
    <input ref={imageInput} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={e=>reference(e.target.files?.[0])}/><button onClick={()=>imageInput.current?.click()}>Generate neural 3D from reference</button>
    <button className="df-catalog-search" onClick={searchAssets}>Search licensed model catalogs</button>{assets.length>0&&<div className="df-assets">{assets.slice(0,5).map(asset=><a key={`${asset.source}:${asset.id}`} href={asset.viewer_url} target="_blank" rel="noreferrer"><img src={asset.thumbnail} alt=""/><span>{asset.name}<small>{asset.source} · {asset.license}{asset.can_download?' · ready':' · token needed'}</small></span></a>)}</div>}
    <p className="df-reference-note">The uploaded image defines the geometry. Use a clean image of the actual object; the text prompt cannot turn an unrelated image into a hand.</p>
    {job.state==='completed'&&<><button className="df-assemble" onClick={assemble}>Assemble powered-armor kit</button><div className="df-palette"><label><input type="color" value={primary} onChange={e=>setPrimary(e.target.value)}/><span>Primary</span></label><label><input type="color" value={accent} onChange={e=>setAccent(e.target.value)}/><span>Accent</span></label><label><input type="color" value={emissive} onChange={e=>setEmissive(e.target.value)}/><span>Glow</span></label><button onClick={recolor}>Apply colors</button></div><div className="df-downloads">{Object.keys(job.files||{}).filter(x=>x.startsWith('model.')).map(x=><button key={x} onClick={()=>download(x)}>Download {x.split('.')[1].toUpperCase()}</button>)}</div><div className="df-edit"><input value={edit} onChange={e=>setEdit(e.target.value)} onKeyDown={e=>e.key==='Enter'&&modify()} placeholder="Make the fingers thinner…"/><button onClick={modify}>Modify</button></div></>}
    {!terminal.has(job.state)&&<button className="df-danger" onClick={()=>request('designforge_cancel',{job_id:job.id})}>Cancel generation</button>}
   </aside></main></div>;
}
