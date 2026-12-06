"""Build Blender programs exclusively from trusted procedural operations."""
from __future__ import annotations
from pathlib import Path
from .schemas import ModelSpec
from .primitives.kitbash import KITBASH_SCRIPT

def build_script(spec: ModelSpec, job_dir: Path) -> str:
    config={
        "type":spec.object_type,"features":spec.special_features,
        "blue":any(m.emissive for m in spec.materials),"formats":spec.output_formats,
        "quality":spec.quality,
    }
    rendered=SCRIPT.replace("__ROOT__",repr(str(job_dir))).replace("__CFG__",repr(config))
    marker="def hand():"
    return rendered.replace(marker,KITBASH_SCRIPT+"\n"+marker)

SCRIPT=r'''import bpy, math, json, os
from mathutils import Vector
ROOT=__ROOT__; CFG=__CFG__
DETAIL=2 if CFG['quality']=='high' else 1
def progress(state,pct,message): print('DESIGNFORGE_PROGRESS:'+json.dumps({'state':state,'progress':pct,'message':message}),flush=True)
def material(name,color,metal=.7,rough=.3,emission=0):
 m=bpy.data.materials.new(name);m.diffuse_color=(*color,1);m.use_nodes=True;p=m.node_tree.nodes.get('Principled BSDF');p.inputs['Base Color'].default_value=(*color,1);p.inputs['Metallic'].default_value=metal;p.inputs['Roughness'].default_value=rough
 if emission:p.inputs['Emission Color'].default_value=(*color,1);p.inputs['Emission Strength'].default_value=emission
 return m
def finish(o,name,mat,bevel=.08):
 o.name=name;o.data.materials.append(mat)
 if bevel:
  b=o.modifiers.new('Precision bevel','BEVEL');b.width=bevel;b.segments=3 if DETAIL>1 else 2
 return o
def cube(name,loc,scale,mat,bevel=.1,rot=(0,0,0)):
 bpy.ops.mesh.primitive_cube_add(location=loc,rotation=rot);o=bpy.context.object;o.scale=scale;bpy.ops.object.transform_apply(location=False,rotation=False,scale=True);return finish(o,name,mat,bevel)
def cyl(name,loc,r,depth,mat,rot=(0,0,0),verts=32):
 bpy.ops.mesh.primitive_cylinder_add(vertices=verts if DETAIL>1 else 20,radius=r,depth=depth,location=loc,rotation=rot);return finish(bpy.context.object,name,mat,.05)
def sphere(name,loc,scale,mat):
 bpy.ops.mesh.primitive_uv_sphere_add(segments=32 if DETAIL>1 else 20,ring_count=16 if DETAIL>1 else 10,location=loc);o=bpy.context.object;o.scale=scale;bpy.ops.object.transform_apply(location=False,rotation=False,scale=True);return finish(o,name,mat,.04)
def bolt(name,loc,scale=.12,rot=(0,0,0)):
 o=cyl(name,loc,scale,scale*.42,DARK,rot,12);return o
def cable(name,points,r=.055,mat=None):
 curve=bpy.data.curves.new(name,'CURVE');curve.dimensions='3D';curve.bevel_depth=r;curve.bevel_resolution=3 if DETAIL>1 else 1;s=curve.splines.new('BEZIER');s.bezier_points.add(len(points)-1)
 for b,p in zip(s.bezier_points,points):b.co=p;b.handle_left_type='AUTO';b.handle_right_type='AUTO'
 o=bpy.data.objects.new(name,curve);bpy.context.collection.objects.link(o);o.data.materials.append(mat or DARK);return o
def panel(name,loc,scale,rot=(0,0,0),mat=None):return cube(name,loc,scale,mat or SILVER,.14,rot)
def ring(name,loc,major,minor,rot=(0,0,0),mat=None):
 bpy.ops.mesh.primitive_torus_add(major_radius=major,minor_radius=minor,major_segments=32 if DETAIL>1 else 20,minor_segments=10,location=loc,rotation=rot);return finish(bpy.context.object,name,mat or DARK,.025)
def collection(name):c=bpy.data.collections.new(name);bpy.context.scene.collection.children.link(c);return c
def move_to(o,c):
 for old in list(o.users_collection):old.objects.unlink(o)
 c.objects.link(o)
def hand():
 progress('generating_geometry',28,'Building anatomically tapered palm chassis')
 core=collection('HAND_CHASSIS');digits=collection('ARTICULATED_DIGITS');details=collection('MECHANICAL_DETAILS')
 move_to(cube('Palm_Core',(0,0,.7),(2.45,.72,2.7),DARK,.28),core)
 move_to(armor_wedge('Palm_Dorsal_Armor',(0,-.82,.95),4.35,.34,4.75,SILVER,.38),core)
 move_to(armor_wedge('Palm_Knuckle_Plate',(0,-1.04,2.72),4.55,.28,.82,SILVER,.2),core)
 panel_seam('Palm_Armor_Seam',[(-2.0,-1.035,.45),(0,-1.08,.18),(2.0,-1.035,.45)])
 for x in (-1.55,-.52,.52,1.55):move_to(panel('Palm_Rib_'+str(x),(x,-1.04,.8),(.16,.08,1.55),mat=ACCENT if CFG['blue'] else SILVER),details)
 for x in (-2.15,2.15):move_to(cyl('Palm_Side_Rail_'+str(x),(x,0,.6),.18,4.5,DARK,(math.pi/2,0,0)),details)
 progress('generating_geometry',42,'Assembling tapered fingers and knuckle pivots')
 names=['Index','Middle','Ring','Pinky'];xs=[-1.72,-.58,.58,1.72];lens=[1.42,1.62,1.52,1.27];starts=[3.35,3.48,3.42,3.25];thin='thin fingers' in CFG['features'] or 'slim profile' in CFG['features'];basew=.31 if thin else .39
 for fi,(name,x,L,z) in enumerate(zip(names,xs,lens,starts)):
  bend=[-.05,-.13,-.2][fi%3] if DETAIL>1 else 0
  for i,mul in enumerate((1,.82,.68),1):
   seg=L*mul;zz=z+seg/2;o=armor_wedge(f'Finger_{name}_{i:02d}',(x,0,zz),basew*2*(1-.1*i),.88,seg-.15,SILVER,.12,(bend,0,0));move_to(o,digits)
   knuckle_shell(f'Joint_{name}_{i:02d}',(x,0,z),basew*2.65,SILVER)
   if DETAIL>1:move_to(bolt(f'PivotCap_{name}_{i:02d}',(x,-.49,z),.18,(math.pi/2,0,0)),details)
   z+=seg
 progress('generating_geometry',54,'Shaping opposable thumb mechanism')
 thumb=[((-2.55,0,.35),(-.28,-.48,.18)),((-3.28,0,1.18),(-.18,-.64,.12)),((-3.88,0,2.05),(-.1,-.72,.08))]
 for i,(loc,rot) in enumerate(thumb,1):
  move_to(armor_wedge(f'Thumb_{i:02d}',loc,.86,.92,1.66,SILVER,.14,rot),digits);hinge_assembly(f'Thumb_Joint_{i:02d}',(loc[0]+.25,-.02,loc[2]-.52),.95,.42)
 progress('applying_materials',65,'Adding actuators, tendons, vents and fasteners')
 for x in xs:
  servo_module('Servo_'+str(x),(x,.76,2.05),(.48,.2,.6))
  if DETAIL>1:cable('Tendon_'+str(x),[(x,.96,1.45),(x,.98,3.1),(x,.62,4.55)],.045,ACCENT if CFG['blue'] else RUBBER)
 vent_bank('Palm_Vent',(0,-1.07,-.28),5,.72,True)
 wrist_len=1.9 if 'extended wrist' in CFG['features'] else 1.25
 move_to(cyl('Wrist_Rotator',(0,0,-2.35),1.9,wrist_len,DARK,(0,0,0)),core);move_to(ring('Wrist_Bearing',(0,0,-2.95),1.62,.15,mat=SILVER),details);bolt_ring('Wrist_Fasteners',(0,0,-2.96),1.6,10,'xy')
 move_to(panel('Forearm_Frame',(0,0,-4.55-wrist_len/2),(1.78,1.3,2.0),mat=DARK),core);move_to(panel('Forearm_Dorsal_Armor',(0,-1.43,-4.35-wrist_len/2),(1.48,.16,1.62),mat=SILVER),core)
 for z in (-3.65,-4.55,-5.45):
  move_to(bolt('Forearm_Bolt_L_'+str(z),(-1.47,-1.62,z),.14,(math.pi/2,0,0)),details);move_to(bolt('Forearm_Bolt_R_'+str(z),(1.47,-1.62,z),.14,(math.pi/2,0,0)),details)
 if DETAIL>1 or 'visible cables' in CFG['features']:
  cable_bundle('Wrist_Cable_Bundle',[[(-1.35,.9,-2.0),(-1.55,1.25,-3.4),(-1.25,1.2,-5.3)],[(-1.15,1.02,-2.0),(-1.32,1.4,-3.4),(-1.05,1.34,-5.3)],[(1.35,.9,-2.0),(1.55,1.25,-3.4),(1.25,1.2,-5.3)]],.055)
  hydraulic_piston('Forearm_Actuator_L',(-1.15,.72,-3.15),(-.82,.72,-5.7),.1);hydraulic_piston('Forearm_Actuator_R',(1.15,.72,-3.15),(.82,.72,-5.7),.1)
def drone():
 progress('generating_geometry',30,'Building aerodynamic drone fuselage')
 body=collection('DRONE_BODY');rotors=collection('PROPULSION');details=collection('AVIONICS')
 move_to(sphere('Fuselage',(0,0,1.1),(2.5,1.8,.75),DARK),body);move_to(panel('Top_Armor',(0,0,1.75),(1.45,1.05,.18),mat=SILVER),body)
 for i,(x,y) in enumerate(((-3,-2.25),(3,-2.25),(-3,2.25),(3,2.25)),1):
  ang=math.atan2(y,x);move_to(panel(f'Arm_{i}',(x*.55,y*.55,1.05),(2.15,.24,.2),(0,0,ang),DARK),body);move_to(cyl(f'Motor_{i}',(x,y,1.15),.55,.48,SILVER),rotors);move_to(ring(f'Rotor_Guard_{i}',(x,y,1.25),1.18,.07,mat=DARK),rotors)
  for a in (0,math.pi/2):move_to(panel(f'Prop_{i}_{a}',(x,y,1.43),(1.05,.10,.035),(0,0,a),RUBBER),rotors)
  move_to(cyl(f'Landing_{i}',(x*.8,y*.8,.05),.11,1.8,DARK,(0,.15,0)),details)
 move_to(sphere('Gimbal_Camera',(0,-1.7,.25),(.65,.65,.65),DARK),details);move_to(cyl('Camera_Lens',(0,-2.25,.25),.32,.25,GLASS,(math.pi/2,0,0)),details)
 for x in (-.75,0,.75):move_to(panel('Nav_Light_'+str(x),(x,-1.72,1.18),(.18,.06,.09),mat=ACCENT),details)
def arm():
 progress('generating_geometry',30,'Building industrial robotic arm kinematics')
 cyl('Base',(0,0,-4),2.5,1.0,DARK);ring('Base_Bearing',(0,0,-3.45),2.1,.18,mat=SILVER);cyl('Shoulder',(0,0,-2.35),1.45,2.0,SILVER,(math.pi/2,0,0));panel('Upper_Arm',(0,0,.1),(1.05,.8,2.7),(0,.18,0),DARK);cyl('Elbow',(.95,0,2.65),1.25,2.0,SILVER,(math.pi/2,0,0));panel('Forearm',(2.15,0,4.2),(.82,.68,2.35),(0,.62,0),DARK);cyl('Wrist',(3.65,0,5.8),.72,1.15,SILVER,(math.pi/2,0,0));panel('Gripper_Palm',(4.35,0,6.3),(.75,.65,.45),(0,.4,0),DARK)
 for y in (-.62,.62):panel('Gripper_'+str(y),(5.0,y,6.55),(.85,.16,.18),(0,.25,0),SILVER)
 cable('Hydraulic_Line',[(0,1,-2.4),(.2,1,.4),(1.3,1,2.8),(2.8,.85,4.8),(3.7,.7,5.8)],.09,RUBBER)
def helmet():
 progress('generating_geometry',30,'Forming layered helmet shell and visor')
 sphere('Helmet_Shell',(0,0,1.2),(3.0,2.65,3.35),DARK);sphere('Crown_Armor',(0,-.08,1.55),(2.72,2.5,3.05),SILVER)
 panel('Visor',(0,-2.48,1.25),(2.28,.16,1.03),(math.radians(-8),0,0),GLASS)
 panel('Brow_Armor',(0,-2.36,2.55),(2.48,.28,.35),SILVER);ring('Neck_Ring',(0,0,-1.9),2.1,.25,mat=DARK)
 for x in (-2.7,2.7):cyl('Ear_Module_'+str(x),(x,0,.8),.72,.42,DARK,(0,math.pi/2,0));bolt('Ear_Pivot_'+str(x),(x*1.02,-.48,.8),.23,(math.pi/2,0,0))
 for x in (-1.5,-.75,0,.75,1.5):panel('Chin_Vent_'+str(x),(x,-2.42,-.35),(.17,.08,.55),(0,0,x*.08),DARK)
 panel('Visor_Glow',(0,-2.68,1.1),(1.75,.05,.08),mat=ACCENT)
def exosuit():
 progress('generating_geometry',26,'Building powered armour skeleton and torso')
 body=collection('EXOSUIT_BODY');armor=collection('LAYERED_ARMOR');systems=collection('POWER_SYSTEMS')
 move_to(panel('Torso_Core',(0,0,5.4),(2.15,1.05,2.55),mat=DARK),body)
 move_to(armor_wedge('Chest_Armor',(0,-1.18,5.75),4.7,.42,4.35,SUIT_RED,.45),armor)
 move_to(armor_wedge('Abdomen_Armor',(0,-1.08,3.55),3.45,.34,1.45,SUIT_GOLD,.28),armor)
 ring('Arc_Reactor',(0,-1.48,5.75),.72,.14,(math.pi/2,0,0),ACCENT);cyl('Reactor_Core',(0,-1.56,5.75),.5,.18,ACCENT,(math.pi/2,0,0));bolt_ring('Reactor_Fasteners',(0,-1.6,5.75),.88,8,'xz')
 progress('generating_geometry',38,'Shaping helmet, shoulders and articulated arms')
 sphere('Helmet_Core',(0,0,9.05),(1.35,1.18,1.55),SUIT_RED);armor_wedge('Faceplate',(0,-1.12,8.95),2.15,.24,2.45,SUIT_GOLD,.22);panel('Eye_Light_L',(-.48,-1.3,9.25),(.3,.045,.08),mat=ACCENT);panel('Eye_Light_R',(.48,-1.3,9.25),(.3,.045,.08),mat=ACCENT)
 for side in (-1,1):
  sx=side;armor_wedge('Shoulder_Pauldron_'+str(side),(sx*3.05,0,7.05),1.75,2.2,1.05,SUIT_RED,.2,(0,side*.18,0));sphere('Shoulder_Joint_'+str(side),(sx*2.7,0,6.7),(.65,.72,.72),DARK)
  panel('Upper_Arm_'+str(side),(sx*3.15,0,5.25),(.62,.72,1.55),mat=DARK);armor_wedge('Bicep_Armor_'+str(side),(sx*3.25,-.72,5.35),1.15,.28,2.25,SUIT_GOLD,.16)
  hinge_assembly('Elbow_'+str(side),(sx*3.25,0,3.55),1.25,.5);panel('Forearm_'+str(side),(sx*3.25,0,2.25),(.72,.8,1.35),mat=DARK);armor_wedge('Gauntlet_'+str(side),(sx*3.25,-.82,2.2),1.35,.3,2.45,SUIT_RED,.18)
  sphere('Repulsor_'+str(side),(sx*3.25,-.9,.75),(.46,.24,.46),ACCENT)
 progress('generating_geometry',52,'Building pelvis, powered legs and boots')
 panel('Pelvis_Core',(0,0,1.75),(1.75,1.05,.85),mat=DARK);armor_wedge('Pelvis_Armor',(0,-1.12,1.82),3.65,.35,1.35,SILVER,.3)
 for side in (-1,1):
  x=side*1.15;sphere('Hip_Joint_'+str(side),(x,0,.75),(.62,.7,.7),DARK);panel('Thigh_'+str(side),(x,0,-1.15),(.72,.86,1.85),mat=DARK);armor_wedge('Thigh_Armor_'+str(side),(x,-.9,-1.05),1.35,.3,2.9,SILVER,.18)
  hinge_assembly('Knee_'+str(side),(x,0,-3.25),1.35,.56);armor_wedge('Knee_Plate_'+str(side),(x,-.9,-3.2),1.1,.28,.95,SILVER,.14)
  panel('Shin_Core_'+str(side),(x,0,-5.15),(.76,.88,1.8),mat=DARK);armor_wedge('Shin_Armor_'+str(side),(x,-.92,-5.0),1.4,.32,3.05,SILVER,.2);panel('Boot_'+str(side),(x,-.45,-7.05),(.9,1.35,.62),mat=DARK);armor_wedge('Boot_Armor_'+str(side),(x,-1.55,-6.9),1.65,.32,1.15,SILVER,.18)
 cable_bundle('Spine_Cables',[[(-.35,.98,6.8),(-.42,1.22,4.5),(-.35,1.05,2.4)],[(.35,.98,6.8),(.42,1.22,4.5),(.35,1.05,2.4)]],.065)
 vent_bank('Chest_Vents',(0,-1.43,4.45),6,.45,True)
def mobius():
 progress('generating_geometry',30,'Calculating a single-sided half-twist surface')
 nu=192 if DETAIL>1 else 96;nv=24 if DETAIL>1 else 14;radius=3.2;width=1.25
 verts=[];faces=[]
 for i in range(nu):
  u=2*math.pi*i/nu
  for j in range(nv):
   v=-width/2+width*j/(nv-1);x=(radius+v*math.cos(u/2))*math.cos(u);y=(radius+v*math.cos(u/2))*math.sin(u);z=v*math.sin(u/2);verts.append((x,y,z))
 for i in range(nu):
  ni=(i+1)%nu
  for j in range(nv-1):
   a=i*nv+j;b=ni*nv+j;c=ni*nv+j+1;d=i*nv+j+1
   if ni==0:b=nv-1-j;c=nv-2-j
   faces.append((a,b,c,d))
 mesh=bpy.data.meshes.new('Mobius_Surface');mesh.from_pydata(verts,[],faces);mesh.update();o=bpy.data.objects.new('Mobius_Strip',mesh);bpy.context.collection.objects.link(o);o.data.materials.append(SUIT_GOLD)
 solid=o.modifiers.new('Precision_Thickness','SOLIDIFY');solid.thickness=.16;solid.offset=0
 bevel=o.modifiers.new('Polished_Edges','BEVEL');bevel.width=.055;bevel.segments=3
 for p in mesh.polygons:p.use_smooth=True
def product():
 progress('generating_geometry',30,'Building refined product concept enclosure')
 panel('Product_Core',(0,0,0),(2.9,2.0,1.25),mat=DARK);panel('Top_Shell',(0,0,1.36),(2.65,1.75,.18),mat=SILVER)
 for x in (-2.45,-1.65,-.85,.85,1.65,2.45):panel('Vent_'+str(x),(x,-2.03,.15),(.18,.07,.55),mat=RUBBER)
 ring('Control_Dial',(0,-2.18,.5),.48,.12,(math.pi/2,0,0),SILVER);cyl('Dial_Core',(0,-2.28,.5),.34,.16,DARK,(math.pi/2,0,0));panel('Status_Light',(1.6,-2.12,.6),(.65,.05,.08),mat=ACCENT)
bpy.ops.object.select_all(action='SELECT');bpy.ops.object.delete(use_global=False)
SILVER=material('Aerospace Silver',(.43,.5,.58),.9,.2);DARK=material('Matte Black Alloy',(.018,.024,.035),.62,.48);RUBBER=material('Technical Rubber',(.012,.014,.018),.05,.78);ACCENT=material('Vesper Blue',(0,.12,.75),.25,.16,5 if CFG['blue'] else 0);GLASS=material('Smoked Glass',(.025,.08,.13),.25,.12);SUIT_RED=material('Powered Armor Red',(.42,.012,.018),.82,.2);SUIT_GOLD=material('Titanium Gold',(.72,.32,.045),.9,.16)
kind=CFG['type'];{'mobius_strip':mobius,'mechanical_hand':hand,'robotic_arm':arm,'drone':drone,'helmet':helmet,'exosuit':exosuit}.get(kind,product)()
progress('applying_materials',68,'Finalizing PBR materials and edge treatment')
progress('rendering_preview',76,'Framing studio camera and three-point lighting')
meshes=[o for o in bpy.context.scene.objects if o.type=='MESH'];mins=Vector((1e9,)*3);maxs=Vector((-1e9,)*3)
for o in meshes:
 for c in o.bound_box:
  w=o.matrix_world@Vector(c);mins.x=min(mins.x,w.x);mins.y=min(mins.y,w.y);mins.z=min(mins.z,w.z);maxs.x=max(maxs.x,w.x);maxs.y=max(maxs.y,w.y);maxs.z=max(maxs.z,w.z)
center=(mins+maxs)/2;size=max(maxs-mins);bpy.ops.object.camera_add(location=center+Vector((size*1.25,-size*1.65,size*.9)));cam=bpy.context.object;cam.name='Studio_Camera';bpy.context.scene.camera=cam
def track(o,target=center):o.rotation_euler=(target-o.location).to_track_quat('-Z','Y').to_euler()
track(cam)
for name,loc,energy,area in [('Key',(8,-10,14),1500,7),('Fill',(-9,-5,7),900,6),('Rim',(5,8,12),1200,5)]:bpy.ops.object.light_add(type='AREA',location=center+Vector(loc));l=bpy.context.object;l.name=name;l.data.energy=energy;l.data.shape='DISK';l.data.size=area;track(l)
sc=bpy.context.scene;sc.render.engine='BLENDER_EEVEE';sc.render.resolution_x=720;sc.render.resolution_y=720;sc.render.resolution_percentage=100;sc.render.image_settings.file_format='PNG';sc.render.filepath=os.path.join(ROOT,'preview.png');sc.world.color=(.008,.01,.018);sc.view_settings.look='AgX - Medium High Contrast';bpy.ops.wm.save_as_mainfile(filepath=os.path.join(ROOT,'model.blend'));bpy.ops.render.render(write_still=True)
progress('exporting',88,'Exporting optimized GLB and printable STL')
bpy.ops.object.select_all(action='SELECT');bpy.ops.export_scene.gltf(filepath=os.path.join(ROOT,'model.glb'),export_format='GLB',use_selection=True,export_apply=True)
if 'stl' in CFG['formats']:
 try:bpy.ops.wm.stl_export(filepath=os.path.join(ROOT,'model.stl'),export_selected_objects=True)
 except Exception:
  try:bpy.ops.export_mesh.stl(filepath=os.path.join(ROOT,'model.stl'),use_selection=True)
  except Exception:pass
polys=sum(len(o.data.polygons) for o in meshes);valid=bool(meshes) and polys<300000 and all(math.isfinite(v) for o in meshes for v in (*o.location,*o.scale))
open(os.path.join(ROOT,'validation.json'),'w').write(json.dumps({'valid':valid,'mesh_count':len(meshes),'polygon_count':polys,'errors':[] if valid else ['Invalid or excessive geometry'],'warnings':[]},indent=2));progress('validating',96,'Validating bounds, transforms and polygon budget')
'''
