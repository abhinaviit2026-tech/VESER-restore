# Vesper DesignForge

DesignForge turns a typed or spoken hard-surface modeling request into a validated `ModelSpec`, assembles a trusted Blender Python program, runs Blender headlessly, renders a preview, validates the scene, and exports browser-ready GLB plus BLEND/STL where enabled. Jobs stream real stage changes over Vesper's existing WebSocket and remain isolated under `data/designforge/jobs/<job-id>`.

## Setup

1. Install Blender 4.x from blender.org. Add `blender` to PATH or set `BLENDER_EXECUTABLE` to the full `blender.exe` path.
2. Install Python dependencies with the project's existing requirements and start `python vesper_bridge.py`.
3. Start the UI with `cd cursor`, `npm install`, then `npm run dev`.
4. Say or type “Create a futuristic mechanical hand.”

Configuration:

```env
DESIGNFORGE_ENABLED=true
BLENDER_EXECUTABLE=
DESIGNFORGE_DATA_DIR=data/designforge
DESIGNFORGE_MAX_RUNTIME_SECONDS=300
DESIGNFORGE_MAX_POLYGONS=300000
DESIGNFORGE_DEFAULT_FORMATS=glb,blend
DESIGNFORGE_ENABLE_STL=true
DESIGNFORGE_AUTO_CORRECTION=true
```

Run a real smoke test with `python -m vesper_os.designforge.smoke_test`. Blender output and errors are captured in each job's `generation.log`.

## Protocol

The existing WebSocket accepts `designforge_create`, `designforge_get`, `designforge_modify`, `designforge_cancel`, `designforge_delete`, and `designforge_file`. Progress arrives as `designforge_progress`. File requests are allowlisted and returned as base64 so local filesystem paths are never exposed.

## Security and extension

Prompts never become executable source. They become validated Pydantic data; trusted procedural helpers alone assemble Blender code. Job IDs and filenames are allowlisted, subprocesses use argument arrays without a shell, runtime is bounded, and Blender jobs are cancellable. Add new procedural categories in `script_builder.py` and select them from `planner.py`. Future cloud/image-to-3D, FreeCAD, or OpenSCAD implementations can implement `ModelGenerationProvider` while retaining storage, events, validation, and UI.

The current trusted template library includes a detailed articulated mechanical hand, quad-rotor surveillance drone, industrial robotic arm, layered sci-fi helmet, and a generic product/device enclosure. High-quality models use extra bevel segments, fasteners, cables, vents, layered armor, PBR material separation, automatic bounds-based camera framing, and a three-point studio rig. Modification commands understand material changes, emissive-light removal, thinner fingers, extended wrists, visible cables, and increased detail.

## Neural providers and curated assets

`DESIGNFORGE_PROVIDER=auto` prefers an installed Hunyuan3D adapter for text-to-3D, then uses the trusted Blender procedural provider as a safe fallback. Set `HUNYUAN3D_ROOT` and `HUNYUAN3D_ENTRYPOINT` to an official local checkout. SF3D image reconstruction is enabled by setting `SF3D_ROOT`; its model is gated and requires the user to accept the upstream Hugging Face terms. Neural outputs are never served directly: DesignForge imports them into Blender, normalizes transforms, adds studio lighting, renders a preview, validates polygon limits, and re-exports isolated GLB/BLEND/STL files.

The official Hunyuan repository is checked out under `tools/Hunyuan3D-2`. Run `powershell -ExecutionPolicy Bypass -File scripts/setup_designforge_ai.ps1` only after reviewing and accepting its upstream non-commercial license. Use a dedicated CUDA environment; the normal Vesper Python environment intentionally remains lightweight. On a 4 GB RTX 3050, geometry-only low-VRAM inference is the practical ceiling, and all texture diffusion must remain disabled. Close Blender and other GPU-heavy applications before inference.

Licensed kitbash files can be placed in `data/designforge/assets`. The catalog indexes only GLB, GLTF, OBJ, FBX, and BLEND files inside that root and uses filename tags for retrieval. This lets teams add curated armour, servos, joints, panels, and mechanical components without granting prompts filesystem access.

V1 targets procedural hard-surface concepts. It does not promise AAA characters, topology ready for animation, watertight manufacturing output, or engineering tolerances. STL availability depends on the Blender build's exporter.
