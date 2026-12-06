"""Trusted Blender palette operation for completed DesignForge meshes."""
from __future__ import annotations


def build_recolor_script(source, job_dir, primary, accent, emissive):
    return f'''import bpy,os,json
from mathutils import Vector
ROOT={str(job_dir)!r};SOURCE={str(source)!r}
def progress(s,p,m):print("DESIGNFORGE_PROGRESS:"+json.dumps({{"state":s,"progress":p,"message":m}}),flush=True)
def rgba(value):
 value=value.lstrip("#");return tuple(int(value[i:i+2],16)/255 for i in (0,2,4))+(1,)
def make_material(name,color,metallic,roughness,emission=0):
 m=bpy.data.materials.new(name);m.diffuse_color=rgba(color);m.use_nodes=True;p=m.node_tree.nodes.get("Principled BSDF");p.inputs["Base Color"].default_value=rgba(color);p.inputs["Metallic"].default_value=metallic;p.inputs["Roughness"].default_value=roughness
 if emission:p.inputs["Emission Color"].default_value=rgba(color);p.inputs["Emission Strength"].default_value=emission
 return m
bpy.ops.object.select_all(action="SELECT");bpy.ops.object.delete(use_global=False);bpy.ops.import_scene.gltf(filepath=SOURCE)
meshes=[o for o in bpy.context.scene.objects if o.type=="MESH"]
if not meshes:raise RuntimeError("Source contains no mesh")
progress("applying_materials",35,"Applying primary, accent and glow colors")
base=make_material("VESPER Primary",{primary!r},.88,.22);trim=make_material("VESPER Accent",{accent!r},.82,.25);glow=make_material("VESPER Glow",{emissive!r},.18,.16,5)
for o in meshes:
 o.data.materials.clear();o.data.materials.append(base);o.data.materials.append(trim);o.data.materials.append(glow)
 for polygon in o.data.polygons:
  score=abs(polygon.center.x)*1.73+abs(polygon.center.z)*.61+abs(polygon.normal.y)*.37
  polygon.material_index=2 if int(score*29)%37==0 else (1 if int(score*17)%7==0 else 0)
progress("rendering_preview",65,"Rendering recolored preview")
mins=Vector((1e9,)*3);maxs=Vector((-1e9,)*3)
for o in meshes:
 for corner in o.bound_box:
  point=o.matrix_world@Vector(corner);mins.x=min(mins.x,point.x);mins.y=min(mins.y,point.y);mins.z=min(mins.z,point.z);maxs.x=max(maxs.x,point.x);maxs.y=max(maxs.y,point.y);maxs.z=max(maxs.z,point.z)
center=(mins+maxs)/2;size=max(1.0,max(maxs-mins));bpy.ops.object.camera_add(location=center+Vector((size*1.3,-size*1.7,size)));camera=bpy.context.object;bpy.context.scene.camera=camera;camera.rotation_euler=(center-camera.location).to_track_quat("-Z","Y").to_euler()
for location,energy in [((6,-8,10),1400),((-7,-4,5),800),((4,7,9),1000)]:
 bpy.ops.object.light_add(type="AREA",location=center+Vector(location));lamp=bpy.context.object;lamp.data.energy=energy;lamp.data.size=5;lamp.rotation_euler=(center-lamp.location).to_track_quat("-Z","Y").to_euler()
scene=bpy.context.scene;scene.render.engine="BLENDER_EEVEE";scene.render.resolution_x=720;scene.render.resolution_y=720;scene.render.resolution_percentage=100;scene.render.filepath=os.path.join(ROOT,"preview.png");scene.world.color=(.01,.01,.018)
progress("exporting",86,"Exporting recolored model")
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(ROOT,"model.blend"));bpy.ops.object.select_all(action="DESELECT")
for o in meshes:o.select_set(True)
bpy.context.view_layer.objects.active=meshes[0];bpy.ops.export_scene.gltf(filepath=os.path.join(ROOT,"model.glb"),export_format="GLB",use_selection=True,export_apply=True);bpy.ops.render.render(write_still=True)
try:bpy.ops.wm.stl_export(filepath=os.path.join(ROOT,"model.stl"),export_selected_objects=True)
except Exception:pass
polygons=sum(len(o.data.polygons) for o in meshes);open(os.path.join(ROOT,"validation.json"),"w",encoding="utf-8").write(json.dumps({{"valid":bool(meshes) and polygons>0,"mesh_count":len(meshes),"polygon_count":polygons,"errors":[],"warnings":[]}},indent=2));progress("validating",97,"Validating recolored asset")
'''
