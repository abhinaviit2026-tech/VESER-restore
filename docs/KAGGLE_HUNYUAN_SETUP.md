# Kaggle T4 Hunyuan3D batch worker for VESPER

The recommended integration is tunnel-free. VESPER versions a private Kaggle
input dataset, starts a private GPU kernel, polls it, then downloads its output.

## One-time setup

1. Install the CLI: `python -m pip install kaggle`.
2. Create a Kaggle API token and place `kaggle.json` in `%USERPROFILE%/.kaggle/`.
3. Put your Kaggle username in `.env` as `KAGGLE_USERNAME`.
4. Keep the default private dataset/kernel slugs or customize them.
5. Upload one or more references in VESPER. The first job creates the private
   dataset and private GPU kernel; subsequent jobs version and rerun them.

The kernel output contract is `result.glb`, `preview.png`, `manifest.json`, and
`generation.log`. VESPER downloads these and opens the GLB in its existing viewer.

Cancellation stops local polling and prevents result ingestion. Kaggle does not
currently expose a reliable CLI stop operation for every kernel state, so the
remote run may finish and count against quota after local cancellation.

## Optional fixed tunnel

Only a Cloudflare Named Tunnel hostname may be set with
`HUNYUAN3D_NAMED_TUNNEL_URL`. Temporary `*.trycloudflare.com` Quick Tunnel URLs
are ignored and must never be stored in `.env`.

## Legacy interactive worker

VESPER uses this worker for high-quality reference-image jobs whenever
`HUNYUAN3D_REMOTE_URL` and `HUNYUAN3D_REMOTE_TOKEN` are configured. Otherwise,
reference jobs use local TripoSR.

## Start the free worker

1. Sign in to Kaggle and create a new Notebook.
2. In **Notebook options**, turn **Internet** on.
3. Set **Accelerator** to **GPU T4 x2**. The worker uses one 16 GB T4.
4. Import [vesper_kaggle_hunyuan_t4.ipynb](../notebooks/vesper_kaggle_hunyuan_t4.ipynb).
5. Run all cells in order. The first run installs the official Hunyuan3D-2
   repository and downloads the Mini Turbo weights.
6. The final cell prints values like:

   ```text
   HUNYUAN3D_REMOTE_URL=https://random-words.trycloudflare.com
   HUNYUAN3D_REMOTE_TOKEN=a-long-random-token
   ```

7. Copy both lines into local VESPER `.env`, then restart `vesper_bridge.py`.
8. Keep the Kaggle session running. Upload a clean reference in DesignForge;
   the UI badge should read **Kaggle T4 · Hunyuan3D-2**.

## Important behavior

- The tunnel URL changes whenever Kaggle restarts; update `.env` each time.
- The bearer token protects the public tunnel. Do not post it publicly.
- Kaggle sessions and GPU quota are temporary. VESPER reports a clear error if
  the worker has stopped.
- Default output is shape-only because Hunyuan texture synthesis can consume
  about 16 GB. Local Blender still cleans topology, unwraps UVs, decimates, and
  exports the final GLB.
- Use a clean three-quarter reference. Multiple views or a licensed curated
  base mesh are still needed for accurate hidden armor panels.

## Local quality settings

```dotenv
DESIGNFORGE_PROVIDER=auto
HUNYUAN3D_REMOTE_OCTREE=256
HUNYUAN3D_REMOTE_STEPS=20
HUNYUAN3D_REMOTE_TEXTURE=false
HUNYUAN3D_REMOTE_TIMEOUT_SECONDS=1800
```

Start at octree `256` on T4. `384` can improve detail but uses more memory.
