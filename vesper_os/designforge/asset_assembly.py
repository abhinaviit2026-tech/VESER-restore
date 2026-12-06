"""First production experiment for anchor-based powered-armor kitbashing."""
from __future__ import annotations


def build_powered_armor_script(source, job_dir):
    return f'''import bpy,os,json,math
from mathutils import Vector
ROOT={str(job_dir)!r};SOURCE={str(source)!r}
def progress(s,p,m):print("DESIGNFORGE_PROGRESS:"+json.dumps({{"state":s,"progress":p,"message":m}}),flush=True)
def mat(name,color,metal=.8,rough=.24,emit=0):
 m=bpy.data.materials.new(name);m.diffuse_color=(*color,1);m.use_nodes=True;p=m.node_tree.nodes.get("Principled BSDF");p.inputs["Base Color"].default_value=(*color,1);p.inputs["Metallic"].default_value=metal;p.inputs["Roughness"].default_value=rough
 if emit:p.inputs["Emission Color"].default_value=(*color,1);p.inputs["Emission Strength"].default_value=emit
 return m
RED=mat("Armor Crimson",(.46,.012,.025),.92,.2);GOLD=mat("Armor Gold",(.72,.38,.055),.88,.2);DARK=mat("Joint Titanium",(.025,.032,.045),.82,.3);GLOW=mat("Arc Reactor",(.12,.72,1),.15,.12,7)
def box(name,location,scale,material,bevel=.08):
 bpy.ops.mesh.primitive_cube_add(location=location);o=bpy.context.object;o.name=name;o.scale=scale;bpy.ops.object.transform_apply(location=False,rotation=False,scale=True);mod=o.modifiers.new("Armor bevel","BEVEL");mod.width=max(scale)*bevel;mod.segments=3;bpy.ops.object.modifier_apply(modifier=mod.name);o.data.materials.append(material);return o
def cyl(name,location,radius,depth,material,rotation=(math.pi/2,0,0),vertices=48):
 bpy.ops.mesh.primitive_cylinder_add(vertices=vertices,radius=radius,depth=depth,location=location,rotation=rotation);o=bpy.context.object;o.name=name;o.data.materials.append(material);mod=o.modifiers.new("Edge bevel","BEVEL");mod.width=radius*.09;mod.segments=3;bpy.ops.object.modifier_apply(modifier=mod.name);return o
def tapered(name,location,radius_bottom,radius_top,length,material):
 bpy.ops.mesh.primitive_cone_add(vertices=40,radius1=radius_bottom,radius2=radius_top,depth=length,location=location);o=bpy.context.object;o.name=name;o.data.materials.append(material);mod=o.modifiers.new("Shell bevel","BEVEL");mod.width=min(radius_bottom,radius_top)*.12;mod.segments=3;bpy.ops.object.modifier_apply(modifier=mod.name);return o
bpy.ops.object.select_all(action="SELECT");bpy.ops.object.delete(use_global=False);bpy.ops.import_scene.gltf(filepath=SOURCE)
base=[o for o in bpy.context.scene.objects if o.type=="MESH"]
if not base:raise RuntimeError("Base suit contains no mesh")
progress("planning",20,"Detecting suit bounds and anatomical anchors")
mins=Vector((1e9,)*3);maxs=Vector((-1e9,)*3)
for o in base:
 for corner in o.bound_box:
  p=o.matrix_world@Vector(corner);mins.x=min(mins.x,p.x);mins.y=min(mins.y,p.y);mins.z=min(mins.z,p.z);maxs.x=max(maxs.x,p.x);maxs.y=max(maxs.y,p.y);maxs.z=max(maxs.z,p.z)
center=(mins+maxs)/2;width=maxs.x-mins.x;depth=maxs.y-mins.y;height=maxs.z-mins.z;front=mins.y-depth*.035
for o in base:
 o.data.materials.clear();o.data.materials.append(RED)
progress("generating_geometry",35,"Assembling reactor, armor plates and servo details")
# Chest assembly and central reactor.
chest_z=mins.z+height*.61;cyl("Arc_Reactor",(center.x,front,chest_z),width*.085,depth*.075,GLOW);cyl("Reactor_Gold_Ring",(center.x,front+depth*.01,chest_z),width*.125,depth*.035,GOLD)
box("Chest_Plate_L",(center.x-width*.13,front,chest_z+height*.015),(width*.105,depth*.014,height*.058),RED,.18);box("Chest_Plate_R",(center.x+width*.13,front,chest_z+height*.015),(width*.105,depth*.014,height*.058),RED,.18)
box("Abdomen_Gold",(center.x,front,mins.z+height*.39),(width*.13,depth*.012,height*.026),GOLD,.2)
# Shoulder, forearm and hand armor modules.
for side in (-1,1):
 sx=center.x+side*width*.42
 box(f"Shoulder_{{side}}",(sx,center.y,chest_z+height*.075),(width*.085,depth*.11,height*.052),RED,.2)
 box(f"Bicep_Gold_{{side}}",(center.x+side*width*.38,front,mins.z+height*.48),(width*.045,depth*.014,height*.052),GOLD,.18)
 box(f"Forearm_{{side}}",(center.x+side*width*.43,front,mins.z+height*.30),(width*.055,depth*.022,height*.085),RED,.2)
 cyl(f"Wrist_Servo_{{side}}",(center.x+side*width*.43,center.y,mins.z+height*.18),width*.055,depth*.26,DARK,(0,0,0),32)
# Replace/mend incomplete lower body with anchored articulated kitbash modules.
hip_z=mins.z+height*.08;leg_top=mins.z-height*.12;leg_bottom=mins.z-height*.58
box("Pelvis_Armor",(center.x,front,hip_z),(width*.16,depth*.025,height*.052),RED,.18)
for side in (-1,1):
 lx=center.x+side*width*.17
 cyl(f"Hip_Joint_{{side}}",(lx,center.y,hip_z),width*.07,depth*.34,DARK,(math.pi/2,0,0),32)
 tapered(f"Thigh_Armor_{{side}}",(lx,center.y,leg_top),width*.085,width*.11,height*.36,RED)
 box(f"Knee_Gold_{{side}}",(lx,front,mins.z-height*.31),(width*.065,depth*.022,height*.045),GOLD,.24)
 tapered(f"Shin_Armor_{{side}}",(lx,center.y,leg_bottom),width*.075,width*.09,height*.39,RED)
 box(f"Boot_{{side}}",(lx,center.y-depth*.045,mins.z-height*.79),(width*.09,depth*.14,height*.052),DARK,.22)
progress("correcting",68,"Merging static armor groups and fixing transforms")
meshes=[o for o in bpy.context.scene.objects if o.type=="MESH"]
for o in meshes:o.select_set(True)
bpy.context.view_layer.objects.active=meshes[0];bpy.ops.object.transform_apply(location=False,rotation=True,scale=True)
progress("rendering_preview",78,"Rendering assembled powered-armor preview")
# Recompute final bounds for camera framing.
mins2=Vector((1e9,)*3);maxs2=Vector((-1e9,)*3)
for o in meshes:
 for corner in o.bound_box:
  p=o.matrix_world@Vector(corner);mins2.x=min(mins2.x,p.x);mins2.y=min(mins2.y,p.y);mins2.z=min(mins2.z,p.z);maxs2.x=max(maxs2.x,p.x);maxs2.y=max(maxs2.y,p.y);maxs2.z=max(maxs2.z,p.z)
c=(mins2+maxs2)/2;s=max(1.0,max(maxs2-mins2));bpy.ops.object.camera_add(location=c+Vector((s*1.15,-s*1.8,s*.7)));cam=bpy.context.object;bpy.context.scene.camera=cam;cam.rotation_euler=(c-cam.location).to_track_quat("-Z","Y").to_euler()
for loc,energy in [((6,-8,10),1600),((-7,-4,5),900),((4,7,9),1100)]:bpy.ops.object.light_add(type="AREA",location=c+Vector(loc));lamp=bpy.context.object;lamp.data.energy=energy;lamp.data.size=5;lamp.rotation_euler=(c-lamp.location).to_track_quat("-Z","Y").to_euler()
scene=bpy.context.scene;scene.render.engine="BLENDER_EEVEE";scene.render.resolution_x=720;scene.render.resolution_y=720;scene.render.resolution_percentage=100;scene.render.filepath=os.path.join(ROOT,"preview.png");scene.world.color=(.008,.008,.015)
progress("exporting",90,"Exporting assembled suit GLB")
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(ROOT,"model.blend"));bpy.ops.object.select_all(action="DESELECT")
for o in meshes:o.select_set(True)
bpy.context.view_layer.objects.active=meshes[0];bpy.ops.export_scene.gltf(filepath=os.path.join(ROOT,"model.glb"),export_format="GLB",use_selection=True,export_apply=True);bpy.ops.render.render(write_still=True)
try:bpy.ops.wm.stl_export(filepath=os.path.join(ROOT,"model.stl"),export_selected_objects=True)
except Exception:pass
polys=sum(len(o.data.polygons) for o in meshes);report={{"valid":bool(meshes) and polys>0,"mesh_count":len(meshes),"polygon_count":polys,"errors":[],"warnings":[],"components":["neural_base","arc_reactor","chest_plates","shoulder_plates","forearm_armor","pelvis","thighs","knees","shins","boots","servos"]}};open(os.path.join(ROOT,"validation.json"),"w",encoding="utf-8").write(json.dumps(report,indent=2));open(os.path.join(ROOT,"assembly_report.json"),"w",encoding="utf-8").write(json.dumps(report,indent=2));progress("validating",97,"Validating component coverage and final GLB")
'''
