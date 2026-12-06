# Local Image-to-3D in VESPER

Reference-image jobs in DesignForge use TripoSR first. The pipeline removes the
background with `rembg`, reconstructs a mesh with TripoSR, then launches Blender
in the background to remove loose geometry, merge nearby vertices, recalculate
normals, decimate to the requested polygon budget, smart-unwrap UVs, render a
preview, save `model.blend`, and export `model.glb`.

## One-time setup

From the VESPER project directory, run:

```powershell
.\scripts\setup_triposr.ps1
```

Use `-CpuOnly` if CUDA is unavailable. Add the printed `TRIPOSR_PYTHON` line to
your `.env`, restart `vesper_bridge.py`, and click **Generate from reference
image** in DesignForge. The model checkpoint is downloaded on the first run.

## RTX 3050 4GB behavior

The provider first tries CUDA with a 192 marching-cubes resolution and a 2048
chunk size. CUDA memory failures retry at 128/512, then fall back to CPU at the
same low resolution. Every phase is sent through the existing `designforge_progress`
WebSocket event and the job remains on a background thread. Blender cleanup is
headless and the finished model opens in VESPER's web viewer by default; set
`DESIGNFORGE_OPEN_BLENDER_ON_SUCCESS=true` only when a separate Blender window
is explicitly wanted.

## Provider swapping

`ProviderRouter` owns selection. Set `DESIGNFORGE_PROVIDER` to `triposr`,
`pixal3d`, `hunyuan3d`, `sf3d`, or `procedural`. New providers implement the
same `generate(spec, job, emit)` interface and return the same DesignForge
`GenerationResult`, so the UI, files, Blender cleanup, and job API do not need
to change.
