"""Free Hugging Face ZeroGPU Pixal3D provider."""
from __future__ import annotations
import importlib.util, json, os, shutil, uuid
from pathlib import Path
from .external import _cleanup_script
from ..schemas import GenerationResult, ValidationResult

class HuggingFacePixal3DProvider:
    name="huggingface_pixal3d"
    def __init__(self,storage,runner):self.storage=storage;self.runner=runner;self.space=os.getenv("HF_PIXAL3D_SPACE","TencentARC/Pixal3D")
    @property
    def available(self):return importlib.util.find_spec("gradio_client") is not None
    def generate(self,spec,job,emit):
        source=getattr(job,"source_image_path",None)
        if not source:raise RuntimeError("Neural-quality generation requires a reference image. Use 'Generate from reference image'.")
        from gradio_client import Client, handle_file
        try:
            from dotenv import load_dotenv
            load_dotenv(Path(__file__).resolve().parents[3]/".env",override=False)
        except Exception:pass
        token=os.getenv("HF_TOKEN") or os.getenv("HUGGINGFACE_TOKEN")
        emit("planning",12,"Connecting to free Pixal3D ZeroGPU worker")
        client=Client(self.space,token=token,verbose=False)
        raw_client=Client(self.space,token=token,verbose=False,download_files=False)
        emit("generating_geometry",22,"Removing background and aligning reference")
        processed=client.predict(image=handle_file(source),api_name="/preprocess")
        session=uuid.uuid4().hex
        emit("generating_geometry",34,"Pixal3D is reconstructing neural geometry and PBR texture")
        result=raw_client.predict(handle_file(processed),42,1024,7.5,.7,12,5.0,7.5,.5,12,3.0,1.0,0.0,12,3.0,-1.0,"deg",session,api_name="/generate_3d")
        state_path=result.get("state_path") if isinstance(result,dict) else None
        if not state_path:raise RuntimeError("Pixal3D returned no latent state")
        emit("exporting",72,"Decoding Pixal3D PBR asset")
        generated=client.predict(state_path,min(spec.target_polycount or 120000,120000),1024,session,api_name="/extract_glb_api")
        remote_path=getattr(generated,"path",None) or (generated.get("path") if isinstance(generated,dict) else generated)
        if not remote_path or not Path(remote_path).exists():raise RuntimeError("Pixal3D returned no GLB file")
        job_dir=self.storage.directory(job.id);source_glb=job_dir/"pixal3d_source.glb";shutil.copy2(remote_path,source_glb)
        emit("correcting",80,"Applying Blender transforms, lighting and export cleanup")
        script=job_dir/"generated_script.py";script.write_text(_cleanup_script(source_glb,job_dir),encoding="utf-8")
        ok,error=self.runner.run(job.id,script,job_dir/"generation.log",lambda e:emit(e["state"],e["progress"],e["message"]))
        if not ok:raise RuntimeError(error)
        files={p.name:p.name for p in job_dir.iterdir() if p.name in ("model.glb","model.blend","model.stl","preview.png") and p.stat().st_size}
        validation=ValidationResult.model_validate(json.loads((job_dir/"validation.json").read_text()))
        return GenerationResult(files=files,validation=validation)
