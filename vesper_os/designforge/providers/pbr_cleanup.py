"""PBR-safe wrapper around the shared Blender cleanup workflow."""
from .external import _cleanup_script as _base_cleanup_script


def _cleanup_script(source, job_dir, target_polycount=80000):
    script = _base_cleanup_script(source, job_dir, target_polycount)
    old = '''progress("correcting",77,"UV unwrapping optimized mesh")\nfor o in meshes:\n bpy.context.view_layer.objects.active=o;o.select_set(True)\n bpy.ops.object.mode_set(mode="EDIT");bpy.ops.mesh.select_all(action="SELECT");bpy.ops.uv.smart_project(island_margin=0.02);bpy.ops.object.mode_set(mode="OBJECT");o.select_set(False)'''
    new = '''progress("correcting",77,"Preserving authored PBR UVs and rig skinning")'''
    script = script.replace(old, new)
    script = script.replace('for o in meshes:o.select_set(True)\nbpy.context.view_layer.objects.active=meshes[0]', 'for o in meshes:o.select_set(True)\nfor o in bpy.context.scene.objects:\n if o.type=="ARMATURE":o.select_set(True)\nbpy.context.view_layer.objects.active=meshes[0]')
    script = script.replace('use_selection=True,export_apply=True', 'use_selection=True,export_apply=False,export_animations=True')
    return script
