"""Pixazo Pixal3D async image-to-GLB adapter.

Pixal3D's documented gateway accepts an image URL, queues a request, and exposes
the result through a status endpoint. Text-only requests must first provide a
reference image URL (for example from a configured concept-image service).
"""
from __future__ import annotations
import json, os, time, urllib.request
from pathlib import Path
from .external import _cleanup_script
from ..schemas import GenerationResult, ValidationResult

class Pixal3DProvider:
    name="pixal3d"
    def __init__(self,storage,runner):
        self.storage=storage;self.runner=runner;self.key=os.getenv("PIXAL3D_API_KEY","");self.endpoint=os.getenv("PIXAL3D_ENDPOINT","https://gateway.pixazo.ai/pixal3d/v1/pixal3d-request");self.reference=os.getenv("PIXAL3D_REFERENCE_IMAGE_URL","");self.timeout=int(os.getenv("PIXAL3D_TIMEOUT_SECONDS","900"))
    @property
    def available(self):return bool(self.key and self.reference)
    def generate(self,spec,job,emit):
        if not self.key:raise RuntimeError("PIXAL3D_API_KEY is not configured")
        if not self.reference:raise RuntimeError("PIXAL3D_REFERENCE_IMAGE_URL is required because Pixal3D API is image-to-3D")
        payload={"image_url":self.reference,"resolution":1024,"ss_guidance_strength":7.5,"ss_guidance_rescale":.7,"ss_sampling_steps":12,"shape_slat_guidance_strength":7.5,"shape_slat_guidance_rescale":.5,"shape_slat_sampling_steps":12,"tex_slat_guidance_strength":1,"tex_slat_sampling_steps":12,"mesh_scale":1,"max_num_tokens":49152,"decimation_target":min(spec.target_polycount or 200000,200000),"texture_size":1024,"remesh":True}
        req=urllib.request.Request(self.endpoint,data=json.dumps(payload).encode(),headers={"Content-Type":"application/json","Cache-Control":"no-cache","Ocp-Apim-Subscription-Key":self.key},method="POST")
        emit("generating_geometry",24,"Submitting reference to Pixal3D")
        try:
            with urllib.request.urlopen(req,timeout=60) as response:created=json.loads(response.read())
        except Exception as exc:raise RuntimeError(f"Pixal3D request failed: {exc}")
        request_id=created.get("request_id") or created.get("id")
        if not request_id:raise RuntimeError("Pixal3D did not return a request id")
        status_url=f"https://gateway.pixazo.ai/v2/requests/status/{request_id}"
        deadline=time.monotonic()+self.timeout;result=None
        while time.monotonic()<deadline:
            poll=urllib.request.Request(status_url,headers={"Ocp-Apim-Subscription-Key":self.key})
            with urllib.request.urlopen(poll,timeout=60) as response:result=json.loads(response.read())
            state=str(result.get("status","")).upper();emit("generating_geometry",min(72,30+int((time.monotonic()-(deadline-self.timeout))/self.timeout*40)),f"Pixal3D status: {state.lower()}")
            if state in ("COMPLETED","SUCCEEDED"):break
            if state in ("FAILED","ERROR","CANCELLED"):raise RuntimeError(result.get("error") or f"Pixal3D status: {state}")
            time.sleep(4)
        else:raise RuntimeError("Pixal3D request timed out")
        urls=(result.get("output") or {}).get("media_url") or []
        if isinstance(urls,str):urls=[urls]
        if not urls:raise RuntimeError("Pixal3D completed without a model URL")
        job_dir=self.storage.directory(job.id);source=job_dir/"pixal3d_source.glb"
        with urllib.request.urlopen(urls[0],timeout=120) as response:source.write_bytes(response.read())
        emit("correcting",76,"Importing Pixal3D mesh into Blender for cleanup")
        script=job_dir/"generated_script.py";script.write_text(_cleanup_script(source,job_dir),encoding="utf-8")
        ok,error=self.runner.run(job.id,script,job_dir/"generation.log",lambda e:emit(e["state"],e["progress"],e["message"]))
        if not ok:raise RuntimeError(error)
        files={p.name:p.name for p in job_dir.iterdir() if p.name in ("model.glb","model.blend","model.stl","preview.png") and p.stat().st_size}
        validation=ValidationResult.model_validate(json.loads((job_dir/"validation.json").read_text()))
        return GenerationResult(files=files,validation=validation)
