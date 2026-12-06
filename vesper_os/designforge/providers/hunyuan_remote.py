"""Remote Hunyuan3D-2 provider for a free Kaggle/Colab GPU worker."""
from __future__ import annotations

import base64
import json
import os
import threading
import urllib.error
import urllib.request
import time
from pathlib import Path

from .external import _cleanup_script
from ..schemas import GenerationResult, ValidationResult


class HunyuanRemoteProvider:
    name = "hunyuan3d_remote"

    def __init__(self, storage, runner) -> None:
        self.storage = storage
        self.runner = runner
        named=os.getenv("HUNYUAN3D_NAMED_TUNNEL_URL", "").rstrip("/")
        legacy=os.getenv("HUNYUAN3D_REMOTE_URL", "").rstrip("/")
        self.endpoint = named or (legacy if "trycloudflare.com" not in legacy.lower() else "")
        self.token = os.getenv("HUNYUAN3D_REMOTE_TOKEN", "")
        self.timeout = int(os.getenv("HUNYUAN3D_REMOTE_TIMEOUT_SECONDS", "1800"))
        self._cancelled: set[str] = set()
        self._lock = threading.Lock()
        self._health_checked_at = 0.0
        self._healthy = False

    @property
    def available(self) -> bool:
        return self.endpoint.startswith(("https://", "http://")) and bool(self.token)

    @property
    def healthy(self) -> bool:
        if not self.available:return False
        if time.monotonic()-self._health_checked_at<30:return self._healthy
        self._health_checked_at=time.monotonic()
        try:
            request=urllib.request.Request(f"{self.endpoint}/health",headers={"Authorization":f"Bearer {self.token}","User-Agent":"VESPER-DesignForge/1.0"})
            with urllib.request.urlopen(request,timeout=3) as response:self._healthy=response.status==200
        except Exception:self._healthy=False
        return self._healthy

    def cancel(self, job_id: str) -> bool:
        with self._lock:
            self._cancelled.add(job_id)
        return True

    def _check_cancelled(self, job_id: str) -> None:
        with self._lock:
            if job_id in self._cancelled:
                raise RuntimeError("Generation cancelled")

    def generate(self, spec, job, emit) -> GenerationResult:
        if not self.available:
            raise RuntimeError("Kaggle Hunyuan worker is not configured")
        source = getattr(job, "source_image_path", None)
        if not source:
            raise RuntimeError("Hunyuan high-quality mode requires a reference image")

        job_dir = self.storage.directory(job.id)
        source_path = Path(source)
        payload = {
            "image": base64.b64encode(source_path.read_bytes()).decode("ascii"),
            "seed": int(os.getenv("HUNYUAN3D_REMOTE_SEED", "1234")),
            "octree_resolution": int(os.getenv("HUNYUAN3D_REMOTE_OCTREE", "256")),
            "num_inference_steps": int(os.getenv("HUNYUAN3D_REMOTE_STEPS", "20")),
            "guidance_scale": float(os.getenv("HUNYUAN3D_REMOTE_GUIDANCE", "5.0")),
            "face_count": int(spec.target_polycount or 80000),
            "texture": os.getenv("HUNYUAN3D_REMOTE_TEXTURE", "false").lower() in ("1", "true", "yes"),
            "type": "glb",
        }
        body = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            f"{self.endpoint}/generate",
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.token}",
                "User-Agent": "VESPER-DesignForge/1.0",
            },
        )
        emit("generating_geometry", 28, "Uploading reference to Kaggle T4 Hunyuan worker")
        self._check_cancelled(job.id)
        try:
            emit("generating_geometry", 42, "Hunyuan3D-2 is synthesizing high-resolution geometry")
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                mesh_bytes = response.read()
                content_type = response.headers.get("Content-Type", "")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[-1200:]
            raise RuntimeError(f"Kaggle Hunyuan worker returned HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise RuntimeError(f"Kaggle Hunyuan worker is unreachable: {exc}") from exc
        self._check_cancelled(job.id)
        if "json" in content_type.lower() or len(mesh_bytes) < 1024:
            raise RuntimeError(f"Kaggle Hunyuan worker returned no GLB: {mesh_bytes[:500]!r}")

        raw_mesh = job_dir / "hunyuan_remote.glb"
        raw_mesh.write_bytes(mesh_bytes)
        emit("correcting", 68, "Hunyuan mesh received; running local Blender cleanup")
        script = job_dir / "generated_script.py"
        script.write_text(
            _cleanup_script(raw_mesh, job_dir, spec.target_polycount or 80000),
            encoding="utf-8",
        )
        ok, error = self.runner.run(
            job.id,
            script,
            job_dir / "generation.log",
            lambda event: emit(event["state"], event["progress"], event["message"]),
        )
        if not ok:
            raise RuntimeError(error)
        files = {
            path.name: path.name
            for path in job_dir.iterdir()
            if path.name in ("model.glb", "model.blend", "model.stl", "preview.png") and path.stat().st_size
        }
        validation = ValidationResult.model_validate(
            json.loads((job_dir / "validation.json").read_text(encoding="utf-8"))
        )
        with self._lock:
            self._cancelled.discard(job.id)
        return GenerationResult(files=files, validation=validation)
