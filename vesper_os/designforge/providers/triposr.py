"""Local TripoSR image-to-3D provider tuned for constrained GPUs."""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

from .external import _cleanup_script
from ..schemas import GenerationResult, ValidationResult
import json


class TripoSRProvider:
    name = "triposr"

    def __init__(self, storage, runner, root: str | None = None) -> None:
        self.storage = storage
        self.runner = runner
        configured = root or os.getenv("TRIPOSR_ROOT", "tools/TripoSR")
        self.root = Path(configured).resolve()
        self.python = os.getenv("TRIPOSR_PYTHON") or self._bundled_python() or shutil.which("python")
        self.timeout = int(os.getenv("TRIPOSR_MAX_RUNTIME_SECONDS", "1800"))
        self._processes: dict[str, subprocess.Popen] = {}
        self._lock = threading.Lock()

    @property
    def available(self) -> bool:
        return bool(self.python and (self.root / "run.py").is_file())

    @staticmethod
    def _bundled_python() -> str | None:
        """Prefer the project-local setup environment without requiring .env edits."""
        candidate = Path(__file__).resolve().parents[3] / "tools" / "triposr-env" / "Scripts" / "python.exe"
        return str(candidate) if candidate.is_file() else None

    def cancel(self, job_id: str) -> bool:
        with self._lock:
            process = self._processes.get(job_id)
        if process and process.poll() is None:
            process.terminate()
            return True
        return False

    def generate(self, spec, job, emit) -> GenerationResult:
        if not self.available:
            raise RuntimeError("TripoSR is not installed. Set TRIPOSR_ROOT to the official checkout.")
        if not job.source_image_path:
            raise RuntimeError("TripoSR requires a reference image. Use Generate from reference image.")

        job_dir = self.storage.directory(job.id)
        prepared = job_dir / "reference.png"
        emit("planning", 14, "Removing reference-image background with rembg")
        self._remove_background(Path(job.source_image_path), prepared)

        attempts = [
            ("cuda:0", 2048, 192, "GPU quality"),
            ("cuda:0", 512, 128, "GPU low-memory"),
            ("cpu", 4096, 128, "CPU fallback"),
        ]
        last_error = ""
        for attempt, (device, chunk, resolution, label) in enumerate(attempts):
            emit("generating_geometry", 26 + attempt * 12, f"TripoSR {label}: reconstructing geometry")
            ok, error, mesh = self._run_triposr(job.id, prepared, job_dir, device, chunk, resolution, emit)
            if ok and mesh:
                emit("correcting", 70, "Cleaning TripoSR mesh in Blender")
                script = job_dir / "generated_script.py"
                script.write_text(_cleanup_script(mesh, job_dir, spec.target_polycount or 80000), encoding="utf-8")
                success, blender_error = self.runner.run(
                    job.id, script, job_dir / "generation.log", lambda event: emit(event["state"], event["progress"], event["message"])
                )
                if not success:
                    raise RuntimeError(blender_error)
                self._open_finished_scene(job_dir / "model.blend")
                files = {p.name: p.name for p in job_dir.iterdir() if p.name in ("model.glb", "model.blend", "model.stl", "preview.png") and p.stat().st_size}
                validation = ValidationResult.model_validate(json.loads((job_dir / "validation.json").read_text(encoding="utf-8")))
                return GenerationResult(files=files, validation=validation)
            last_error = error
            if not self._is_memory_error(error) and device != "cuda:0":
                break
            emit("correcting", 38 + attempt * 12, f"{label} could not complete; reducing memory usage")
        raise RuntimeError(f"TripoSR failed after GPU and CPU fallback: {last_error}")

    def _remove_background(self, source: Path, destination: Path) -> None:
        # The bridge can run from the user's normal Python while TripoSR lives
        # in its isolated environment, so run rembg with that same interpreter.
        worker = (
            "from pathlib import Path; from PIL import Image; from rembg import new_session,remove; "
            "import sys; image=Image.open(sys.argv[1]).convert('RGBA'); result=remove(image,session=new_session('u2net')); "
            "backdrop=Image.new('RGBA',result.size,(127,127,127,255)); "
            "Image.alpha_composite(backdrop,result).convert('RGB').save(sys.argv[2])"
        )
        try:
            result = subprocess.run(
                [self.python, "-c", worker, str(source), str(destination)],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, shell=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RuntimeError("rembg preprocessing could not start. Run scripts/setup_triposr.ps1.") from exc
        if result.returncode or not destination.is_file():
            detail = (result.stderr or result.stdout or "unknown rembg error")[-1200:]
            raise RuntimeError(f"rembg preprocessing failed: {detail}")

    def _run_triposr(self, job_id, image, job_dir, device, chunk, resolution, emit):
        output_dir = job_dir / f"triposr_{device.replace(':', '_')}_{resolution}"
        output_dir.mkdir(exist_ok=True)
        # Official run.py writes to output_dir/<image-index>/mesh.glb but does
        # not create the per-image directory unless optional rendering is on.
        (output_dir / "0").mkdir(parents=True, exist_ok=True)
        command = [
            self.python, str(self.root / "run.py"), str(image), "--device", device,
            "--chunk-size", str(chunk), "--mc-resolution", str(resolution),
            "--no-remove-bg", "--output-dir", str(output_dir), "--model-save-format", "glb",
        ]
        log_path = job_dir / "triposr.log"
        try:
            with log_path.open("a", encoding="utf-8") as log:
                process = subprocess.Popen(command, cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                           text=True, encoding="utf-8", errors="replace", shell=False)
                with self._lock:
                    self._processes[job_id] = process
                started = time.monotonic()
                for line in process.stdout:
                    log.write(line); log.flush()
                    if time.monotonic() - started > self.timeout:
                        process.kill()
                        return False, f"TripoSR exceeded {self.timeout} seconds", None
                    low = line.lower()
                    if "initializing model" in low:
                        emit("generating_geometry", 42, "Loading TripoSR model")
                    elif "running model" in low:
                        emit("generating_geometry", 50, "Inferring neural 3D representation")
                    elif "extracting mesh" in low:
                        emit("generating_geometry", 60, "Extracting TripoSR mesh")
                    elif "exporting mesh" in low:
                        emit("exporting", 66, "Writing TripoSR GLB")
                code = process.wait(timeout=max(1, self.timeout - int(time.monotonic() - started)))
                mesh = output_dir / "0" / "mesh.glb"
                if code == 0 and mesh.is_file() and mesh.stat().st_size:
                    return True, "", mesh
                return False, log_path.read_text(encoding="utf-8", errors="replace")[-4000:], None
        except subprocess.TimeoutExpired:
            process.kill()
            return False, f"TripoSR exceeded {self.timeout} seconds", None
        finally:
            with self._lock:
                self._processes.pop(job_id, None)

    @staticmethod
    def _is_memory_error(error: str) -> bool:
        low = error.lower()
        return any(term in low for term in ("out of memory", "cuda oom", "cuda error", "cublas", "memory"))

    def _open_finished_scene(self, blend_file: Path) -> None:
        """Show the cleaned result in Blender after the non-blocking export."""
        enabled = os.getenv("DESIGNFORGE_OPEN_BLENDER_ON_SUCCESS", "false").lower()
        if enabled not in ("1", "true", "yes") or not self.runner.executable or not blend_file.is_file():
            return
        try:
            subprocess.Popen([self.runner.executable, str(blend_file)], shell=False)
        except OSError:
            # The GLB has already been generated; a viewer launch must not turn
            # an otherwise successful background job into a failure.
            pass
