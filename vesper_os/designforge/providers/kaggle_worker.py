"""Tunnel-free Kaggle batch provider for multipart Hunyuan3D jobs."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

from ..schemas import GenerationResult, ValidationResult


class KaggleCommandError(RuntimeError):
    pass


class Kaggle3DWorker:
    name = "kaggle_hunyuan3d_2mv"

    def __init__(self, storage, runner=None, command_runner=None):
        self.storage = storage
        self.runner = runner
        self.command_runner = command_runner or self._run
        self.username = os.getenv("KAGGLE_USERNAME", "").strip()
        credential_file=Path.home()/".kaggle"/"kaggle.json"
        if not self.username and credential_file.exists():
            try:self.username=json.loads(credential_file.read_text(encoding="utf-8")).get("username","").strip()
            except Exception:pass
        self.dataset_slug = os.getenv("KAGGLE_3D_DATASET_SLUG", "vesper-3d-job-input").strip()
        self.kernel_slug = os.getenv("KAGGLE_3D_KERNEL_SLUG", "vesper-hunyuan3d-batch-worker").strip()
        self.timeout = int(os.getenv("KAGGLE_3D_TIMEOUT_SECONDS", "3600"))
        self.poll_seconds = max(5, int(os.getenv("KAGGLE_3D_POLL_SECONDS", "20")))
        self.retries = max(0, int(os.getenv("KAGGLE_3D_RETRIES", "1")))
        self.worker_template = Path(os.getenv("KAGGLE_3D_WORKER_DIR", "kaggle/vesper_hunyuan_worker")).resolve()
        self._cancelled: set[str] = set()
        self._lock = threading.Lock()
        self._submission_lock = threading.Lock()

    @property
    def available(self):
        credentials = Path.home()/".kaggle"/"kaggle.json"
        access_token = Path.home()/".kaggle"/"access_token"
        return bool(self.username and self.dataset_slug and self.kernel_slug and self.worker_template.exists() and (credentials.exists() or access_token.exists() or os.getenv("KAGGLE_KEY") or os.getenv("KAGGLE_API_TOKEN")))

    def cancel(self, job_id):
        with self._lock:self._cancelled.add(job_id)
        return True

    def _check_cancelled(self, job_id):
        with self._lock:
            if job_id in self._cancelled:raise RuntimeError("Generation cancelled")

    @staticmethod
    def semantic_parts(prompt, explicit=None):
        if explicit:return [explicit]
        low=prompt.lower()
        if any(x in low for x in ("suit","armor","armour","exoskeleton")):
            return ["helmet","chest","back","shoulder_left","shoulder_right","arm_left","arm_right","gauntlet_left","gauntlet_right","pelvis","thigh_left","thigh_right","shin_left","shin_right","boot_left","boot_right"]
        if "hand" in low:return ["palm","thumb","index_finger","middle_finger","ring_finger","little_finger","wrist_cuff"]
        return ["main"]

    def _run(self, args, cwd=None, timeout=300):
        try:
            result=subprocess.run(args,cwd=cwd,text=True,capture_output=True,timeout=timeout,check=False)
        except (OSError,subprocess.TimeoutExpired) as exc:raise KaggleCommandError(f"Kaggle command failed to start: {exc}") from exc
        if result.returncode:raise KaggleCommandError((result.stderr or result.stdout or "Kaggle command failed")[-2000:])
        return result.stdout

    def _kaggle(self, *args, cwd=None, timeout=300):
        executable=os.getenv("KAGGLE_EXECUTABLE") or shutil.which("kaggle")
        if not executable:raise KaggleCommandError("Kaggle CLI is not installed. Run: python -m pip install kaggle")
        return self.command_runner([executable,*args],cwd=cwd,timeout=timeout)

    def _create_bundle(self, spec, job):
        root=self.storage.directory(job.id)/"kaggle_bundle";root.mkdir(parents=True,exist_ok=True)
        refs=root/"references";refs.mkdir(exist_ok=True);copied=[]
        for index,value in enumerate(job.source_image_paths or ([job.source_image_path] if job.source_image_path else [])):
            source=Path(value);suffix=source.suffix.lower() if source.suffix.lower() in {".png",".jpg",".jpeg",".webp"} else ".png"
            target=refs/f"reference_{index:02d}{suffix}";shutil.copy2(source,target);copied.append(f"references/{target.name}")
        output_format=(spec.output_formats or ["glb"])[0]
        payload={"schema_version":1,"job_id":job.id,"prompt":job.original_prompt,"part_name":job.part_name,"parts":self.semantic_parts(job.original_prompt,job.part_name),"reference_images":copied,"required_views":["front","back","left","right"],"quality_preset":job.quality_preset or spec.quality,"output_format":output_format,"settings":{"checkpoint":"tencent/Hunyuan3D-2mv","variant":"Turbo","low_vram":True,"target_polycount":spec.target_polycount or 80000,"texture":True}}
        (root/"job.json").write_text(json.dumps(payload,indent=2),encoding="utf-8")
        (root/"dataset-metadata.json").write_text(json.dumps({"title":f"VESPER 3D job {job.id}","id":f"{self.username}/{self.dataset_slug}","licenses":[{"name":"other"}]}),encoding="utf-8")
        return root,payload

    def _upload_dataset(self, bundle):
        ref=f"{self.username}/{self.dataset_slug}"
        try:self._kaggle("datasets","status",ref,timeout=60);exists=True
        except KaggleCommandError:exists=False
        if exists:self._kaggle("datasets","version","-p",str(bundle),"-m","VESPER batch job","--dir-mode","zip",timeout=600)
        else:self._kaggle("datasets","create","-p",str(bundle),"--dir-mode","zip",timeout=600)

    def _push_kernel(self, job_dir):
        work=job_dir/"kaggle_kernel";shutil.copytree(self.worker_template,work,dirs_exist_ok=True)
        metadata=json.loads((work/"kernel-metadata.json").read_text(encoding="utf-8"));metadata["id"]=f"{self.username}/{self.kernel_slug}";metadata["dataset_sources"]=[f"{self.username}/{self.dataset_slug}"];metadata["enable_gpu"]=True;metadata["enable_internet"]=True
        (work/"kernel-metadata.json").write_text(json.dumps(metadata,indent=2),encoding="utf-8")
        self._kaggle("kernels","push","-p",str(work),timeout=600)

    def _poll(self, job, emit):
        ref=f"{self.username}/{self.kernel_slug}";started=time.monotonic()
        while time.monotonic()-started<self.timeout:
            self._check_cancelled(job.id)
            output=self._kaggle("kernels","status",ref,timeout=60).lower()
            if any(x in output for x in ("complete","completed")):return
            if any(x in output for x in ("error","failed","cancel")):raise KaggleCommandError(f"Kaggle notebook failed: {output[-1200:]}")
            elapsed=int(time.monotonic()-started)
            if elapsed<120:emit("waiting_for_gpu",min(36,28+elapsed//15),"Waiting for Kaggle GPU")
            elif elapsed<720:emit("generating_geometry",min(64,38+(elapsed-120)//25),"Generating geometry")
            elif elapsed<960:emit("assembling_parts",min(76,66+(elapsed-720)//24),"Assembling parts")
            else:emit("applying_materials",min(88,78+(elapsed-960)//30),"Applying PBR materials")
            time.sleep(self.poll_seconds)
        raise TimeoutError(f"Kaggle generation exceeded {self.timeout} seconds")

    def generate(self, spec, job, emit):
        if not self.available:raise RuntimeError("Kaggle batch worker is not configured; set KAGGLE_USERNAME and install/configure Kaggle CLI")
        if not (job.source_image_paths or job.source_image_path):raise RuntimeError("Kaggle Hunyuan3D-2mv requires at least one reference image")
        directory=self.storage.directory(job.id);emit("preparing_references",20,"Preparing references")
        bundle,_=self._create_bundle(spec,job);last_error=None
        with self._submission_lock:
            for attempt in range(self.retries+1):
                try:
                    self._check_cancelled(job.id);emit("uploading_job",25,"Uploading job")
                    self._upload_dataset(bundle);emit("waiting_for_gpu",28,"Waiting for Kaggle GPU")
                    self._push_kernel(directory);self._poll(job,emit);break
                except Exception as exc:
                    last_error=exc
                    if attempt>=self.retries:raise
                    emit("waiting_for_gpu",28,f"Retrying Kaggle submission ({attempt+2}/{self.retries+1})")
                    time.sleep(min(30,5*(attempt+1)))
        self._check_cancelled(job.id);emit("assembling_parts",72,"Assembling parts");emit("applying_materials",84,"Applying PBR materials");emit("finalizing_glb",92,"Finalizing GLB")
        output_dir=directory/"kaggle_output";output_dir.mkdir(exist_ok=True)
        self._kaggle("kernels","output",f"{self.username}/{self.kernel_slug}","-p",str(output_dir),"--force",timeout=900)
        required={"result.glb":"model.glb","preview.png":"preview.png","manifest.json":"kaggle_manifest.json","generation.log":"generation.log"}
        missing=[]
        for source_name,target_name in required.items():
            matches=list(output_dir.rglob(source_name))
            if not matches:missing.append(source_name);continue
            shutil.copy2(matches[0],directory/target_name)
        if "result.glb" in missing:raise RuntimeError("Kaggle output is missing result.glb; inspect notebook generation.log")
        manifest={}
        if (directory/"kaggle_manifest.json").exists():manifest=json.loads((directory/"kaggle_manifest.json").read_text(encoding="utf-8"))
        validation=ValidationResult(valid=True,mesh_count=int(manifest.get("mesh_count",1)),polygon_count=int(manifest.get("polygon_count",0)),warnings=[f"Missing optional output: {x}" for x in missing if x!="result.glb"])
        (directory/"validation.json").write_text(json.dumps(validation.model_dump(),indent=2),encoding="utf-8")
        with self._lock:self._cancelled.discard(job.id)
        files={x:x for x in ("model.glb","preview.png","generation.log") if (directory/x).exists()}
        return GenerationResult(files=files,validation=validation)
