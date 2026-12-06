from __future__ import annotations
import json, os, re, shutil, threading, time, uuid
from pathlib import Path
from .schemas import GenerationJob

SAFE_FILE=re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$")
ALLOWED={"request.json","model_spec.json","generated_script.py","generation.log","preview.png","model.glb","model.blend","model.stl","validation.json","metadata.json"}

class JobStorage:
    def __init__(self, root=None):
        self.root=Path(root or os.getenv("DESIGNFORGE_DATA_DIR","data/designforge"))/"jobs"
        self.root=self.root.resolve(); self.root.mkdir(parents=True,exist_ok=True)
        self._lock=threading.RLock()
    def directory(self, job_id):
        if not re.fullmatch(r"[a-f0-9]{32}",job_id): raise ValueError("invalid job id")
        p=(self.root/job_id).resolve()
        if self.root not in p.parents: raise ValueError("path traversal")
        return p
    def create(self,job):
        d=self.directory(job.id); d.mkdir(); self.save(job); self.write_json(job.id,"request.json",{"prompt":job.original_prompt}); return d
    def save(self,job): self.write_json(job.id,"metadata.json",job.model_dump(mode="json"))
    def load(self,job_id):
        with self._lock:
            return GenerationJob.model_validate_json((self.directory(job_id)/"metadata.json").read_text("utf-8"))
    def write_json(self,job_id,name,data):
        if name not in ALLOWED: raise ValueError("unsupported job file")
        target=self.directory(job_id)/name
        with self._lock:
            temporary=target.with_name(f".{name}.{uuid.uuid4().hex}.tmp")
            temporary.write_text(json.dumps(data,indent=2),encoding="utf-8")
            # Windows refuses ReplaceFile while antivirus, Explorer, or a status
            # poller has the destination open. Retry briefly; never leave partial JSON.
            for attempt in range(12):
                try:
                    os.replace(temporary,target)
                    break
                except PermissionError:
                    if attempt==11: raise
                    time.sleep(.025*(attempt+1))
    def file(self,job_id,name):
        if name not in ALLOWED or not SAFE_FILE.fullmatch(name): raise ValueError("unsupported job file")
        p=(self.directory(job_id)/name).resolve()
        if self.directory(job_id) not in p.parents: raise ValueError("path traversal")
        return p
    def delete(self,job_id): shutil.rmtree(self.directory(job_id),ignore_errors=True)
    def list(self):
        out=[]
        for p in self.root.glob("*/metadata.json"):
            try: out.append(GenerationJob.model_validate_json(p.read_text("utf-8")))
            except Exception: pass
        return sorted(out,key=lambda x:x.created_at,reverse=True)
