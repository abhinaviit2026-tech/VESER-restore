from __future__ import annotations
import json, os, threading, uuid
from typing import Callable, Protocol
from .blender_runner import BlenderRunner
from .planner import default_spec, modify_spec
from .schemas import GenerationJob, GenerationResult, JobState, ProgressEvent, ValidationResult, now_iso
from .script_builder import build_script
from .storage import JobStorage
from .providers import ProviderRouter
from .assets import AssetLibrary
from .recolor import build_recolor_script
from .asset_assembly import build_powered_armor_script

class ModelGenerationProvider(Protocol):
    def generate(self,spec,job,emit)->GenerationResult: ...

class BlenderProceduralProvider:
    def __init__(self,storage,runner=None):self.storage=storage;self.runner=runner or BlenderRunner()
    def generate(self,spec,job,emit):
        d=self.storage.directory(job.id);script=d/"generated_script.py";script.write_text(build_script(spec,d),encoding="utf-8")
        emit("building_script",20,"Assembled trusted procedural modeling script")
        ok,error=self.runner.run(job.id,script,d/"generation.log",lambda e:emit(e["state"],e["progress"],e["message"]))
        if not ok:raise RuntimeError(error)
        files={x.name:x.name for x in d.iterdir() if x.name in ("model.glb","model.blend","model.stl","preview.png") and x.stat().st_size>0}
        raw=json.loads((d/"validation.json").read_text("utf-8")) if (d/"validation.json").exists() else {"valid":False,"errors":["validation report missing"]}
        validation=ValidationResult.model_validate({k:v for k,v in raw.items() if k in ValidationResult.model_fields})
        if "model.glb" not in files:validation.valid=False;validation.errors.append("GLB export missing")
        if not validation.valid:raise RuntimeError("; ".join(validation.errors))
        return GenerationResult(files=files,validation=validation)

class DesignForgeOrchestrator:
    def __init__(self,storage=None,runner=None,event_sink:Callable[[dict],None]|None=None):
        self.storage=storage or JobStorage();self.provider=BlenderProceduralProvider(self.storage,runner);self.providers=ProviderRouter(self.provider,self.storage,self.provider.runner);self.assets=AssetLibrary();self.event_sink=event_sink or (lambda e:None);self._threads={};self._active_providers={}
        self._recover_interrupted_jobs()
    def _recover_interrupted_jobs(self):
        terminal={JobState.completed,JobState.failed,JobState.cancelled}
        for job in self.storage.list():
            if job.state in terminal:continue
            message="Generation was interrupted by a Vesper restart. Retry the model to continue."
            if message not in job.errors:job.errors.append(message)
            job.state=JobState.failed;job.message=message;job.updated_at=now_iso();self.storage.save(job)
    def _emit(self,job,state,progress,message):
        job.state=JobState(state);job.progress=progress;job.message=message;job.updated_at=now_iso();self.storage.save(job)
        self.event_sink({"type":"designforge_progress",**ProgressEvent(job_id=job.id,state=job.state,progress=progress,message=message).model_dump(mode="json")})
    def create(self,prompt,formats=None,user_id="local",parent=None,spec=None,source_image_path=None,source_image_paths=None,part_name=None,quality_preset="high",search_queries=None):
        paths=list(source_image_paths or ([] if not source_image_path else [source_image_path]))
        if spec is None and search_queries:
            spec=default_spec(prompt,formats)
            spec.search_queries=[str(q).strip() for q in search_queries if str(q).strip()][:6]
        job=GenerationJob(id=uuid.uuid4().hex,user_id=user_id,original_prompt=prompt,parent_job_id=parent,model_spec=spec,source_image_path=paths[0] if paths else None,source_image_paths=paths,part_name=part_name,quality_preset=quality_preset)
        self.storage.create(job);t=threading.Thread(target=self._work,args=(job,formats),daemon=True,name=f"designforge-{job.id[:8]}");self._threads[job.id]=t;t.start();return job
    def _work(self,job,formats):
        try:
            self._emit(job,"planning",8,"Understanding design requirements")
            if not job.model_spec:job.model_spec=default_spec(job.original_prompt,formats)
            self.storage.write_json(job.id,"model_spec.json",job.model_spec.model_dump(mode="json"));self.storage.save(job)
            selected=self.providers.select(job.model_spec, bool(job.source_image_path))
            self._active_providers[job.id]=selected
            job.provider=getattr(selected,"name","blender_procedural");self.storage.save(job)
            self._emit(job,"building_script",18,f"Selected {getattr(selected,'name','Blender procedural')} provider")
            result=selected.generate(job.model_spec,job,lambda s,p,m:self._emit(job,s,p,m));job.files=result.files
            self.storage.write_json(job.id,"validation.json",result.validation.model_dump(mode="json"));self._emit(job,"completed",100,"Your model is ready")
        except Exception as exc:
            job.errors.append(str(exc));self._emit(job,"cancelled" if job.state==JobState.cancelled else "failed",job.progress,str(exc))
        finally:self._threads.pop(job.id,None);self._active_providers.pop(job.id,None)
    def get(self,job_id):return self.storage.load(job_id)
    def list(self):return self.storage.list()
    def modify(self,job_id,instruction):
        parent=self.get(job_id)
        if not parent.model_spec:raise ValueError("source job has no ModelSpec")
        return self.create(instruction,parent=job_id,spec=modify_spec(parent.model_spec,instruction))
    def recolor(self,job_id,primary,accent,emissive):
        import re
        colors=[primary,accent,emissive]
        if not all(isinstance(color,str) and re.fullmatch(r"#[0-9a-fA-F]{6}",color) for color in colors):raise ValueError("invalid color palette")
        parent=self.get(job_id)
        if parent.state!=JobState.completed or "model.glb" not in parent.files:raise ValueError("source model is not complete")
        job=GenerationJob(id=uuid.uuid4().hex,user_id=parent.user_id,original_prompt=f"Recolor {parent.original_prompt}",parent_job_id=parent.id,model_spec=parent.model_spec,provider="blender_recolor")
        self.storage.create(job);thread=threading.Thread(target=self._work_recolor,args=(job,parent,colors),daemon=True,name=f"designforge-color-{job.id[:8]}");self._threads[job.id]=thread;thread.start();return job
    def assemble_suit(self,job_id):
        parent=self.get(job_id)
        if parent.state!=JobState.completed or "model.glb" not in parent.files:raise ValueError("source model is not complete")
        job=GenerationJob(id=uuid.uuid4().hex,user_id=parent.user_id,original_prompt=f"Assemble powered armor from {parent.original_prompt}",parent_job_id=parent.id,model_spec=parent.model_spec,provider="asset_assembly")
        self.storage.create(job);thread=threading.Thread(target=self._work_assemble,args=(job,parent),daemon=True,name=f"designforge-assembly-{job.id[:8]}");self._threads[job.id]=thread;thread.start();return job
    def _work_assemble(self,job,parent):
        try:
            self._emit(job,"planning",10,"Planning licensed/project-owned armor components")
            directory=self.storage.directory(job.id);source=self.storage.file(parent.id,"model.glb");script=directory/"generated_script.py";script.write_text(build_powered_armor_script(source,directory),encoding="utf-8")
            ok,error=self.provider.runner.run(job.id,script,directory/"generation.log",lambda event:self._emit(job,event["state"],event["progress"],event["message"]))
            if not ok:raise RuntimeError(error)
            job.files={path.name:path.name for path in directory.iterdir() if path.name in ("model.glb","model.blend","model.stl","preview.png") and path.stat().st_size};self._emit(job,"completed",100,"Assembled powered armor is ready")
        except Exception as exc:job.errors.append(str(exc));self._emit(job,"failed",job.progress,str(exc))
        finally:self._threads.pop(job.id,None)
    def _work_recolor(self,job,parent,colors):
        try:
            self._emit(job,"planning",10,"Preparing armor palette")
            directory=self.storage.directory(job.id);source=self.storage.file(parent.id,"model.glb");script=directory/"generated_script.py";script.write_text(build_recolor_script(source,directory,*colors),encoding="utf-8")
            ok,error=self.provider.runner.run(job.id,script,directory/"generation.log",lambda event:self._emit(job,event["state"],event["progress"],event["message"]))
            if not ok:raise RuntimeError(error)
            job.files={path.name:path.name for path in directory.iterdir() if path.name in ("model.glb","model.blend","model.stl","preview.png") and path.stat().st_size};self._emit(job,"completed",100,"Recolored model is ready")
        except Exception as exc:job.errors.append(str(exc));self._emit(job,"failed",job.progress,str(exc))
        finally:self._threads.pop(job.id,None)
    def cancel(self,job_id):
        job=self.get(job_id)
        if job.state in (JobState.completed,JobState.failed,JobState.cancelled):return job
        active=self._active_providers.get(job_id)
        if active and hasattr(active,"cancel"):active.cancel(job_id)
        self.provider.runner.cancel(job_id);self._emit(job,"cancelled",job.progress,"Generation cancelled");return job
    def delete(self,job_id):self.cancel(job_id);self.storage.delete(job_id)
    def file(self,job_id,name):return self.storage.file(job_id,name)
    def capabilities(self):return {"providers":self.providers.status(),"assets":len(self.assets.index())}
