"""Authenticated Hunyuan3D-2 Mini worker for a Kaggle T4 notebook.

Run this file from the root of the official Hunyuan3D-2 checkout.
"""
from __future__ import annotations

import argparse
import base64
import os
import tempfile
from io import BytesIO

import torch
import trimesh
import uvicorn
from fastapi import FastAPI, Header, HTTPException, Request, Response
from PIL import Image

from hy3dgen.rembg import BackgroundRemover
from hy3dgen.shapegen import (
    DegenerateFaceRemover,
    FaceReducer,
    FloaterRemover,
    Hunyuan3DDiTFlowMatchingPipeline,
)


TOKEN = os.environ.get("VESPER_HUNYUAN_TOKEN", "")
if len(TOKEN) < 20:
    raise RuntimeError("Set VESPER_HUNYUAN_TOKEN to a random value of at least 20 characters")

app = FastAPI(title="VESPER Hunyuan3D Worker")
rembg = None
pipeline = None


@app.on_event("startup")
def load_models() -> None:
    global rembg, pipeline
    if not torch.cuda.is_available():
        raise RuntimeError("Kaggle GPU is disabled; select a T4 accelerator")
    rembg = BackgroundRemover()
    pipeline = Hunyuan3DDiTFlowMatchingPipeline.from_pretrained(
        "tencent/Hunyuan3D-2mini",
        subfolder="hunyuan3d-dit-v2-mini-turbo",
        use_safetensors=True,
        device="cuda",
    )
    pipeline.enable_flashvdm(mc_algo="mc")


def authorize(header: str | None) -> None:
    if header != f"Bearer {TOKEN}":
        raise HTTPException(status_code=401, detail="invalid worker token")


@app.get("/health")
def health(authorization: str | None = Header(default=None)):
    authorize(authorization)
    return {
        "ok": True,
        "provider": "hunyuan3d-2mini-turbo",
        "gpu": torch.cuda.get_device_name(0),
    }


@app.post("/generate")
async def generate(request: Request, authorization: str | None = Header(default=None)):
    authorize(authorization)
    payload = await request.json()
    try:
        image = Image.open(BytesIO(base64.b64decode(payload["image"], validate=True))).convert("RGBA")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"invalid image: {exc}") from exc
    image = rembg(image)
    seed = int(payload.get("seed", 1234))
    mesh = pipeline(
        image=image,
        generator=torch.Generator("cuda").manual_seed(seed),
        octree_resolution=min(384, max(128, int(payload.get("octree_resolution", 256)))),
        num_inference_steps=min(30, max(5, int(payload.get("num_inference_steps", 20)))),
        guidance_scale=float(payload.get("guidance_scale", 5.0)),
        mc_algo="mc",
    )[0]
    mesh = FloaterRemover()(mesh)
    mesh = DegenerateFaceRemover()(mesh)
    mesh = FaceReducer()(mesh, max_facenum=min(150000, int(payload.get("face_count", 80000))))
    with tempfile.NamedTemporaryFile(suffix=".glb") as output:
        mesh.export(output.name)
        output.seek(0)
        result = output.read()
    torch.cuda.empty_cache()
    return Response(result, media_type="model/gltf-binary")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8081)
    args = parser.parse_args()
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
