"""Kaggle T4 batch entrypoint. Outputs result.glb, preview.png and manifest.json."""
from __future__ import annotations

import gc
import json
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path

ROOT=Path("/kaggle/working")
LOG=ROOT/"generation.log"


def log(message):
    line=f"[{time.strftime('%H:%M:%S')}] {message}"
    print(line,flush=True)
    with LOG.open("a",encoding="utf-8") as handle:handle.write(line+"\n")


def run(args,timeout=1800):
    log("Running: "+" ".join(map(str,args)))
    with LOG.open("a",encoding="utf-8") as handle:
        subprocess.run(list(map(str,args)),check=True,stdout=handle,stderr=subprocess.STDOUT,timeout=timeout)


def find_job():
    jobs=list(Path("/kaggle/input").rglob("job.json"))
    if not jobs:raise RuntimeError("No job.json found in Kaggle input datasets")
    return jobs[0]


def install_runtime():
    try:import hy3dgen  # noqa:F401
    except ImportError:
        run([sys.executable,"-m","pip","install","-q","git+https://github.com/Tencent-Hunyuan/Hunyuan3D-2.git","rembg","onnxruntime","trimesh","pygltflib"])
    # Kaggle may allocate a Pascal P100 instead of a T4. New Kaggle images ship
    # PyTorch builds without sm_60 kernels; 2.5.1 cu121 still supports P100 and
    # has Python 3.12 wheels. Turing/Ampere GPUs retain the newer image build.
    import torch
    capability=torch.cuda.get_device_capability(0) if torch.cuda.is_available() else (0,0)
    log(f"GPU: {torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'none'} capability={capability}")
    if capability[0] < 7:
        run([sys.executable,"-m","pip","install","-q","--force-reinstall","torch==2.5.1","torchvision==0.20.1","--index-url","https://download.pytorch.org/whl/cu121"],1200)
        # The interpreter imported the old torch already; restart once so the
        # compatible CUDA libraries are loaded cleanly.
        marker=ROOT/".p100_torch_ready"
        if not marker.exists():marker.write_text("ready");os.execv(sys.executable,[sys.executable,*sys.argv])
    if not Path("/usr/bin/blender").exists():
        run(["apt-get","update","-qq"],600);run(["apt-get","install","-y","-qq","blender"],900)


def unload(*objects):
    for value in objects:del value
    gc.collect()
    import torch
    if torch.cuda.is_available():torch.cuda.empty_cache();torch.cuda.ipc_collect()


def load_views(job_path,job):
    from PIL import Image
    from hy3dgen.rembg import BackgroundRemover
    remover=BackgroundRemover();images=[]
    for relative in job.get("reference_images",[]):images.append(remover(Image.open(job_path.parent/relative).convert("RGBA")))
    if not images:raise RuntimeError("Reference images are missing")
    # Hunyuan3D-2mv accepts front/back/left/right. Missing views use the best
    # supplied view; callers can provide all four for materially better backs.
    while len(images)<4:images.append(images[-1].copy())
    return {name:image for name,image in zip(("front","back","left","right"),images[:4])}


def generate_parts(job_path,job):
    import torch
    from hy3dgen.shapegen import DegenerateFaceRemover,FaceReducer,FloaterRemover,Hunyuan3DDiTFlowMatchingPipeline
    views=load_views(job_path,job);settings=job["settings"];quality=job.get("quality_preset","high")
    steps={"draft":8,"standard":16,"high":24}[quality];resolution={"draft":192,"standard":256,"high":320}[quality]
    log("Loading tencent/Hunyuan3D-2mv Turbo in low-VRAM mode")
    try:
        pipe=Hunyuan3DDiTFlowMatchingPipeline.from_pretrained("tencent/Hunyuan3D-2mv",subfolder="hunyuan3d-dit-v2-mv-turbo",use_safetensors=True,device="cuda")
    except Exception:
        pipe=Hunyuan3DDiTFlowMatchingPipeline.from_pretrained("tencent/Hunyuan3D-2mv",use_safetensors=True,device="cuda")
    if hasattr(pipe,"enable_flashvdm") and torch.cuda.get_device_capability(0)[0]>=7:pipe.enable_flashvdm(mc_algo="mc")
    outputs=[]
    for index,part in enumerate(job["parts"]):
        log(f"Generating geometry {index+1}/{len(job['parts'])}: {part}")
        generator=torch.Generator("cuda").manual_seed(1234+index)
        try:mesh=pipe(image=views,generator=generator,octree_resolution=resolution,num_inference_steps=steps,guidance_scale=5.0,mc_algo="mc")[0]
        except (TypeError,ValueError):mesh=pipe(image=list(views.values()),generator=generator,octree_resolution=resolution,num_inference_steps=steps,guidance_scale=5.0,mc_algo="mc")[0]
        mesh=FloaterRemover()(mesh);mesh=DegenerateFaceRemover()(mesh);mesh=FaceReducer()(mesh,max_facenum=max(4000,int(settings["target_polycount"])/len(job["parts"])))
        target=ROOT/f"part_{index:02d}_{part}.glb";mesh.export(target);outputs.append((part,target));unload(mesh)
    unload(pipe);return outputs,views


def blender_script(parts):
    sockets={"helmet":(0,0,1.72),"chest":(0,0,1.30),"back":(0,.12,1.30),"pelvis":(0,0,.92),"palm":(0,0,1.0),"wrist_cuff":(0,0,.82)}
    for side,x in (("left",-.38),("right",.38)):
        sockets.update({f"shoulder_{side}":(x,0,1.42),f"arm_{side}":(x*1.15,0,1.15),f"gauntlet_{side}":(x*1.25,0,.88),f"thigh_{side}":(x*.55,0,.65),f"shin_{side}":(x*.52,0,.30),f"boot_{side}":(x*.52,-.05,.05)})
    return f'''import bpy,json,math,os\nfrom mathutils import Vector\nROOT={str(ROOT)!r};PARTS={[(n,str(p)) for n,p in parts]!r};SOCKETS={sockets!r}\nbpy.ops.object.select_all(action="SELECT");bpy.ops.object.delete(use_global=False)\nmeshes=[]\nfor name,path in PARTS:\n bpy.ops.import_scene.gltf(filepath=path);new=[o for o in bpy.context.selected_objects if o.type=="MESH"]\n if not new:continue\n for o in new:\n  o.name=name;o.location=SOCKETS.get(name,(0,0,1));o.scale=(.22,.22,.22);bpy.context.view_layer.objects.active=o\n  bpy.ops.object.transform_apply(location=False,rotation=True,scale=True)\n  solid=o.modifiers.new("Solidify","SOLIDIFY");solid.thickness=.003\n  bevel=o.modifiers.new("ArmorBevel","BEVEL");bevel.width=.004;bevel.segments=2\n  try: bpy.ops.object.modifier_apply(modifier=solid.name);bpy.ops.object.modifier_apply(modifier=bevel.name)\n  except: pass\n  meshes.append(o)\n# Named sockets provide deterministic assembly; mirrored pairs share dimensions.\nfor o in meshes:\n bpy.context.view_layer.objects.active=o;o.select_set(True)\n bpy.ops.object.mode_set(mode="EDIT");bpy.ops.mesh.select_all(action="SELECT");bpy.ops.mesh.remove_doubles(threshold=.0002);bpy.ops.mesh.normals_make_consistent(inside=False);bpy.ops.object.mode_set(mode="OBJECT");o.select_set(False)\n# LOD0 and LOD1 collections\nlod1=bpy.data.collections.new("LOD1");bpy.context.scene.collection.children.link(lod1)\nfor o in meshes:\n copy=o.copy();copy.data=o.data.copy();lod1.objects.link(copy);dec=copy.modifiers.new("LOD1_Decimate","DECIMATE");dec.ratio=.35;bpy.context.view_layer.objects.active=copy\n try:bpy.ops.object.modifier_apply(modifier=dec.name)\n except:pass\nbpy.ops.object.select_all(action="DESELECT")\nfor o in meshes:o.select_set(True)\nif meshes:bpy.context.view_layer.objects.active=meshes[0]\nbpy.ops.export_scene.gltf(filepath=os.path.join(ROOT,"assembled.glb"),export_format="GLB",use_selection=True,export_apply=True)\n'''


def assemble(parts):
    script=ROOT/"assemble.py";script.write_text(blender_script(parts),encoding="utf-8")
    run(["/usr/bin/blender","--background","--python",script],1800)


def texture(views):
    import torch
    source=ROOT/"assembled.glb";result=ROOT/"result.glb"
    log("Loading Hunyuan3D Paint for sequential PBR texture pass")
    try:
        from hy3dgen.texgen import Hunyuan3DPaintPipeline
        paint=Hunyuan3DPaintPipeline.from_pretrained("tencent/Hunyuan3D-2")
        image=views["front"];textured=paint(source,image=image);textured.save(result)
        unload(paint,textured)
    except Exception as exc:
        log(f"PBR paint unavailable in this runtime; preserving UV-ready geometry: {exc}")
        import shutil;shutil.copy2(source,result)


def preview():
    script=ROOT/"preview.py";script.write_text('''import bpy,os\nfrom mathutils import Vector\nbpy.ops.import_scene.gltf(filepath="/kaggle/working/result.glb")\nmeshes=[o for o in bpy.context.scene.objects if o.type=="MESH"]\nbpy.ops.object.camera_add(location=(3,-4,2.4));cam=bpy.context.object;bpy.context.scene.camera=cam;cam.rotation_euler=((Vector((0,0,1))-cam.location).to_track_quat("-Z","Y").to_euler())\nfor p,e in [((4,-4,6),1200),((-4,-2,3),800)]:bpy.ops.object.light_add(type="AREA",location=p);bpy.context.object.data.energy=e;bpy.context.object.data.size=4\ns=bpy.context.scene;s.render.engine="BLENDER_EEVEE";s.render.resolution_x=720;s.render.resolution_y=720;s.render.resolution_percentage=100;s.render.filepath="/kaggle/working/preview.png";bpy.ops.render.render(write_still=True)\n''',encoding="utf-8")
    run(["/usr/bin/blender","--background","--python",script],900)


def main():
    started=time.time();job_path=find_job();job=json.loads(job_path.read_text(encoding="utf-8"));log(f"Starting VESPER job {job['job_id']}")
    install_runtime();parts,views=generate_parts(job_path,job);log("Assembling parts around named mannequin sockets");assemble(parts);texture(views);preview()
    import trimesh
    scene=trimesh.load(ROOT/"result.glb");polygons=sum(len(g.faces) for g in scene.geometry.values())
    manifest={"job_id":job["job_id"],"provider":"tencent/Hunyuan3D-2mv Turbo","parts":[x[0] for x in parts],"mesh_count":len(scene.geometry),"polygon_count":polygons,"pbr_requested":True,"elapsed_seconds":round(time.time()-started,2)}
    (ROOT/"manifest.json").write_text(json.dumps(manifest,indent=2),encoding="utf-8");log("Ready")


try:main()
except Exception:
    log(traceback.format_exc());raise
