"""Reusable Jarvis-style hard-surface Blender operations.

This is trusted source injected into generated Blender programs. It receives no
user-authored Python and only composes bounded mesh primitives.
"""

KITBASH_SCRIPT = r'''
def armor_wedge(name,loc,width,depth,height,mat,flare=.18,rot=(0,0,0)):
 xb=width/2;yb=depth/2;z=height/2;xt=max(width/2-flare, width*.28);yt=max(depth/2-flare*.35,depth*.3)
 verts=[(-xb,-yb,-z),(xb,-yb,-z),(xb,yb,-z),(-xb,yb,-z),(-xt,-yt,z),(xt,-yt,z),(xt,yt,z),(-xt,yt,z)]
 faces=[(0,3,2,1),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)]
 me=bpy.data.meshes.new(name+'_Mesh');me.from_pydata(verts,[],faces);me.update();o=bpy.data.objects.new(name,me);bpy.context.collection.objects.link(o);o.location=loc;o.rotation_euler=rot;return finish(o,name,mat,.1)
def servo_module(name,loc,scale=(.5,.35,.65),rot=(0,0,0)):
 x,y,z=scale;housing=cube(name+'_Housing',loc,(x,y,z),DARK,.1,rot)
 cap=cyl(name+'_Drive',(loc[0],loc[1]-y*1.12,loc[2]),min(x,z)*.55,y*.35,SILVER,(math.pi/2,0,0))
 bolt(name+'_Axle',(loc[0],loc[1]-y*1.35,loc[2]),min(x,z)*.22,(math.pi/2,0,0));return housing
def hydraulic_piston(name,a,b,r=.12):
 a=Vector(a);b=Vector(b);delta=b-a;length=delta.length;mid=(a+b)/2;q=delta.to_track_quat('Z','Y')
 outer=cyl(name+'_Cylinder',mid,r*1.5,length*.62,DARK);outer.rotation_mode='QUATERNION';outer.rotation_quaternion=q
 rod=cyl(name+'_Rod',mid+delta.normalized()*length*.28,r,length*.55,SILVER);rod.rotation_mode='QUATERNION';rod.rotation_quaternion=q
 sphere(name+'_Mount_A',a,(r*1.8,)*3,DARK);sphere(name+'_Mount_B',b,(r*1.8,)*3,DARK);return outer
def hinge_assembly(name,loc,width=.9,r=.35,rot=(math.pi/2,0,0)):
 cyl(name+'_Barrel',loc,r,width,DARK,rot);cyl(name+'_Pin',loc,r*.42,width*1.18,SILVER,rot)
 for side in (-1,1):bolt(name+'_Cap_'+str(side),(loc[0],loc[1]-side*width*.58,loc[2]),r*.45,rot)
def cable_bundle(name,paths,r=.035):
 colors=[RUBBER,ACCENT,RUBBER]
 for i,pts in enumerate(paths):cable(name+'_'+str(i),pts,r,colors[i%len(colors)])
def vent_bank(name,origin,count=5,spacing=.34,vertical=True):
 ox,oy,oz=origin
 for i in range(count):
  off=(i-(count-1)/2)*spacing
  loc=(ox+off,oy,oz) if vertical else (ox,oy,oz+off)
  cube(name+'_'+str(i),loc,(spacing*.28,.055,.38) if vertical else (.38,.055,spacing*.28),RUBBER,.025)
def bolt_ring(name,center,radius,count=8,plane='xy'):
 for i in range(count):
  a=math.tau*i/count
  if plane=='xy':loc=(center[0]+math.cos(a)*radius,center[1]+math.sin(a)*radius,center[2]);rot=(0,0,0)
  else:loc=(center[0]+math.cos(a)*radius,center[1],center[2]+math.sin(a)*radius);rot=(math.pi/2,0,0)
  bolt(name+'_'+str(i),loc,.105,rot)
def panel_seam(name,points):cable(name,points,.022,RUBBER)
def knuckle_shell(name,loc,width,mat):
 armor_wedge(name+'_Top',(loc[0],loc[1]-.18,loc[2]+.08),width,.64,.42,mat,.12,(0,0,0));hinge_assembly(name+'_Hinge',loc,width*.92,.31)
'''
