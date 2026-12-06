"""Safe adapters for locally installed open-source 3D generators."""
from __future__ import annotations
import json, os, shutil, subprocess
from pathlib import Path
from ..schemas import GenerationResult, ValidationResult

class ExternalAIProvider:
    """Runs a configured local provider without a shell or prompt-derived paths."""
    def __init__(self,name,root,entrypoint,storage,runner,mode="text",timeout=900):
        self.name=name;self.root=Path(root).resolve() if root else None;self.entrypoint=entrypoint;self.mode=mode;self.timeout=timeout;self.storage=storage;self.runner=runner
    @property
    def available(self):
        return bool(self.root and self.root.is_dir() and (self.root/self.entrypoint).is_file())
    def generate(self,spec,job,emit):
        if not self.available:raise RuntimeError(f"{self.name} is not installed")
        job_dir=self.storage.directory(job.id);out=job_dir/"ai_output";out.mkdir(exist_ok=True)
        python=os.getenv("DESIGNFORGE_AI_PYTHON") or shutil.which("python")
        if self.name=="hunyuan3d":
            cmd=[python,str(self.root/self.entrypoint),"--text",spec.description,"--output",str(out),"--low_vram"]
        else:
            source=getattr(job,"source_image_path",None)
            if not source:raise RuntimeError("This provider requires a reference image")
            cmd=[python,str(self.root/self.entrypoint),str(source),"--output-dir",str(out),"--texture-resolution","512"]
        emit("generating_geometry",35,f"Generating neural mesh with {self.name}")
        result=subprocess.run(cmd,cwd=self.root,capture_output=True,text=True,timeout=self.timeout,shell=False)
        (job_dir/f"{self.name}.log").write_text(result.stdout+"\n"+result.stderr,encoding="utf-8")
        if result.returncode:raise RuntimeError(f"{self.name} failed with exit code {result.returncode}")
        candidates=list(out.rglob("*.glb"))+list(out.rglob("*.obj"))+list(out.rglob("*.ply"))
        if not candidates:raise RuntimeError(f"{self.name} produced no supported mesh")
        emit("correcting",62,"Cleaning topology, transforms and materials in Blender")
        script=job_dir/"generated_script.py";script.write_text(_cleanup_script(candidates[0],job_dir),encoding="utf-8")
        ok,error=self.runner.run(job.id,script,job_dir/"generation.log",lambda event:emit(event["state"],event["progress"],event["message"]))
        if not ok:raise RuntimeError(error)
        files={p.name:p.name for p in job_dir.iterdir() if p.name in ("model.glb","model.blend","model.stl","preview.png") and p.stat().st_size}
        raw=json.loads((job_dir/"validation.json").read_text("utf-8"));validation=ValidationResult.model_validate(raw)
        return GenerationResult(files=files,validation=validation)

class LocalImage3DProvider(ExternalAIProvider):
    """Adapter for Pixal3D/TripoSR-style local image-to-GLB scripts."""
    def generate(self,spec,job,emit):
        if not self.available:raise RuntimeError(f"{self.name} is not installed")
        source=getattr(job,"source_image_path",None)
        if not source:raise RuntimeError(f"{self.name} requires a reference image")
        job_dir=self.storage.directory(job.id);out=job_dir/"ai_output";out.mkdir(exist_ok=True);python=os.getenv("DESIGNFORGE_AI_PYTHON") or shutil.which("python")
        output=out/"neural.glb";cmd=[python,str(self.root/self.entrypoint),"--image",str(source),"--output",str(output),"--low_vram"]
        emit("generating_geometry",35,f"Reconstructing image with {self.name}")
        result=subprocess.run(cmd,cwd=self.root,capture_output=True,text=True,timeout=self.timeout,shell=False)
        (job_dir/f"{self.name}.log").write_text(result.stdout+"\n"+result.stderr,encoding="utf-8")
        if result.returncode or not output.exists():raise RuntimeError(f"{self.name} failed; see generation.log")
        emit("correcting",65,"Cleaning reconstructed mesh in Blender")
        script=job_dir/"generated_script.py";script.write_text(_cleanup_script(output,job_dir),encoding="utf-8")
        ok,error=self.runner.run(job.id,script,job_dir/"generation.log",lambda e:emit(e["state"],e["progress"],e["message"]))
        if not ok:raise RuntimeError(error)
        files={p.name:p.name for p in job_dir.iterdir() if p.name in ("model.glb","model.blend","model.stl","preview.png") and p.stat().st_size}
        validation=ValidationResult.model_validate(json.loads((job_dir/"validation.json").read_text()))
        return GenerationResult(files=files,validation=validation)

def _cleanup_script(source, job_dir, target_polycount=80000):
    """Return the Blender-side, provider-independent mesh finishing workflow."""
    return f'''import bpy,os,json\nfrom mathutils import Vector\nROOT={str(job_dir)!r};SOURCE={str(source)!r};TARGET={int(target_polycount)!r}\ndef progress(s,p,m):print("DESIGNFORGE_PROGRESS:"+json.dumps({{"state":s,"progress":p,"message":m}}),flush=True)\ndef mesh_polys(): return sum(len(o.data.polygons) for o in meshes)\nbpy.ops.object.select_all(action="SELECT");bpy.ops.object.delete(use_global=False)\next=os.path.splitext(SOURCE)[1].lower()\nif ext in (".glb",".gltf"): bpy.ops.import_scene.gltf(filepath=SOURCE)\nelif ext==".obj": bpy.ops.wm.obj_import(filepath=SOURCE)\nelif ext==".ply": bpy.ops.wm.ply_import(filepath=SOURCE)\nelse: raise RuntimeError("Unsupported mesh format: "+ext)\nmeshes=[o for o in bpy.context.scene.objects if o.type=="MESH"]\nif not meshes: raise RuntimeError("Imported asset contains no mesh objects")\nprogress("correcting",70,"Removing loose geometry and merging vertices")\nbpy.ops.object.select_all(action="DESELECT")\nfor o in meshes:\n o.select_set(True);bpy.context.view_layer.objects.active=o\n bpy.ops.object.transform_apply(location=False,rotation=True,scale=True)\n bpy.ops.object.mode_set(mode="EDIT");bpy.ops.mesh.select_all(action="SELECT")\n bpy.ops.mesh.delete_loose(use_verts=True,use_edges=True,use_faces=True)\n bpy.ops.mesh.remove_doubles(threshold=0.0001)\n bpy.ops.mesh.normals_make_consistent(inside=False)\n bpy.ops.object.mode_set(mode="OBJECT");o.select_set(False)\nprogress("correcting",74,"Decimating mesh for the target polygon budget")\ninitial_polys=mesh_polys()\nif initial_polys>TARGET:\n for o in meshes:\n  if not len(o.data.polygons): continue\n  modifier=o.modifiers.new("Vesper_Optimized_Decimate","DECIMATE");modifier.ratio=max(0.02,min(1.0,TARGET/float(initial_polys)))\n  bpy.context.view_layer.objects.active=o;o.select_set(True);bpy.ops.object.modifier_apply(modifier=modifier.name);o.select_set(False)\nprogress("correcting",77,"UV unwrapping optimized mesh")\nfor o in meshes:\n bpy.context.view_layer.objects.active=o;o.select_set(True)\n bpy.ops.object.mode_set(mode="EDIT");bpy.ops.mesh.select_all(action="SELECT");bpy.ops.uv.smart_project(island_margin=0.02);bpy.ops.object.mode_set(mode="OBJECT");o.select_set(False)\nprogress("rendering_preview",80,"Rendering cleaned model preview")\nmins=Vector((1e9,)*3);maxs=Vector((-1e9,)*3)\nfor o in meshes:\n for c in o.bound_box:\n  w=o.matrix_world@Vector(c);mins.x=min(mins.x,w.x);mins.y=min(mins.y,w.y);mins.z=min(mins.z,w.z);maxs.x=max(maxs.x,w.x);maxs.y=max(maxs.y,w.y);maxs.z=max(maxs.z,w.z)\ncenter=(mins+maxs)/2;size=max(1.0,max(maxs-mins))\nbpy.ops.object.camera_add(location=center+Vector((size*1.3,-size*1.7,size)));cam=bpy.context.object;bpy.context.scene.camera=cam;cam.rotation_euler=(center-cam.location).to_track_quat("-Z","Y").to_euler()\nfor loc,e in [((6,-8,10),1400),((-7,-4,5),800),((4,7,9),1000)]:\n bpy.ops.object.light_add(type="AREA",location=center+Vector(loc));l=bpy.context.object;l.data.energy=e;l.data.size=5;l.rotation_euler=(center-l.location).to_track_quat("-Z","Y").to_euler()\nsc=bpy.context.scene;sc.render.engine="BLENDER_EEVEE";sc.render.resolution_x=720;sc.render.resolution_y=720;sc.render.resolution_percentage=100;sc.render.filepath=os.path.join(ROOT,"preview.png");sc.world.color=(.01,.01,.018)\nprogress("exporting",90,"Saving Blender scene and optimized GLB")\nbpy.ops.wm.save_as_mainfile(filepath=os.path.join(ROOT,"model.blend"))\nbpy.ops.object.select_all(action="DESELECT")\nfor o in meshes:o.select_set(True)\nbpy.context.view_layer.objects.active=meshes[0]\nbpy.ops.export_scene.gltf(filepath=os.path.join(ROOT,"model.glb"),export_format="GLB",use_selection=True,export_apply=True)\ntry:bpy.ops.wm.stl_export(filepath=os.path.join(ROOT,"model.stl"),export_selected_objects=True)\nexcept Exception:pass\nbpy.ops.render.render(write_still=True)\npolys=mesh_polys();valid=bool(meshes) and polys>0 and polys<300000\nopen(os.path.join(ROOT,"validation.json"),"w",encoding="utf-8").write(json.dumps({{"valid":valid,"mesh_count":len(meshes),"polygon_count":polys,"errors":[] if valid else ["Invalid neural mesh"],"warnings":[] if polys<=TARGET else ["Mesh is above requested polygon budget"],"cleanup":{{"input_polygons":initial_polys,"target_polygons":TARGET,"output_polygons":polys}}}},indent=2))\nprogress("validating",97,"Validating optimized neural asset")\n'''
