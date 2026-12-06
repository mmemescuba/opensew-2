"""Motion test of the regular-fit shirt on the bundled fitting avatar.

A fresh scene is saved before playback with armature and cloth modifiers active.
Checkpoint renders are evaluated sequentially, never by jumping the cloth cache.
This is not a MetaHuman/Chaos Cloth integration test.
"""
import argparse
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector, Quaternion
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
import regular_fit_shirt as regular
import continuous_shirt as lab


def animate(ctx, rig, avatar, sim):
    fwd, side = avatar.basis(ctx.scene.cd.facing)
    up = Vector((0, 0, 1))
    roles = {}
    for role in ("arm_l", "arm_r", "farm_l", "farm_r", "spine"):
        bone = avatar._find_bone(rig, sim.WALK_BONES[role])
        if bone is None:
            raise RuntimeError("Missing motion bone: " + role)
        roles[role] = bone
    rig.animation_data_clear()
    original = {role: pb.matrix_basis.to_quaternion() for role, pb in roles.items()}
    # A pose -> arms lowered -> reach -> torso rotation -> rest.
    # Angles are experimental motions, not recorded human animation.
    poses = [
        (1, 0.0, 0.0, 0.0, 0.0),
        (25, 0.65, 0.0, 0.10, 0.0),
        (49, 0.36, 0.55, 0.50, 0.0),
        (73, 0.55, 0.20, 0.32, 0.22),
        (97, 0.65, 0.0, 0.10, 0.0),
    ]
    for frame, down, reach, elbow, twist in poses:
        for role, pb in roles.items():
            pb.rotation_mode = "QUATERNION"
            q = Quaternion((1, 0, 0), 0.0)
            if role.startswith("arm_"):
                sign = -1.0 if role.endswith("_l") else 1.0
                drop_axis = sim._local_axis(rig, pb, fwd)
                swing_axis = sim._local_axis(rig, pb, side)
                q = Quaternion(swing_axis, -reach) @ Quaternion(drop_axis, sign*down)
            elif role.startswith("farm_"):
                q = Quaternion(sim._local_axis(rig, pb, side), -elbow)
            elif role == "spine":
                q = Quaternion(sim._local_axis(rig, pb, up), twist)
            pb.rotation_quaternion = q @ original[role]
            pb.keyframe_insert("rotation_quaternion", frame=frame)
    ctx.scene.frame_start = 1
    ctx.scene.frame_end = 97
    ctx.scene.render.fps = 30
    ctx.scene.frame_set(1)


def collision_report(ctx, garment, body):
    cloth = lab.mesh_snapshot(ctx, garment)
    skin = lab.mesh_snapshot(ctx, body)
    try:
        cloth.calc_loop_triangles()
        skin.calc_loop_triangles()
        def tree(mesh):
            return BVHTree.FromPolygons([v.co for v in mesh.vertices],
                                        [tuple(t.vertices) for t in mesh.loop_triangles],
                                        all_triangles=True)
        bt, gt = tree(skin), tree(cloth)
        inside = 0
        max_depth = 0.0
        for v in cloth.vertices:
            loc, normal, _, _ = bt.find_nearest(v.co)
            if loc is None:
                continue
            depth = -(v.co-loc).dot(normal)
            if depth > 0.004:
                inside += 1
                max_depth = max(max_depth, depth)
        pairs = bt.overlap(gt)
        return {
            "vertices": len(cloth.vertices),
            "suspected_inside_percent": round(100*inside/max(1,len(cloth.vertices)),3),
            "max_suspected_depth_mm": round(max_depth*1000,2),
            "overlapping_triangle_pairs": len(pairs),
        }
    finally:
        bpy.data.meshes.remove(cloth)
        bpy.data.meshes.remove(skin)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--profile", choices=("baseline","precision","clearance"), default="baseline")
    args = p.parse_args(sys.argv[sys.argv.index("--")+1:])
    if not bpy.app.background:
        raise RuntimeError("Run in background Blender")
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import clothing_design
    from clothing_design import avatar, sim
    if not hasattr(bpy.context.scene, "cd"):
        clothing_design.register()
    ctx = bpy.context
    lab.require(bpy.ops.cd.import_character(figure="WOMAN"), "Avatar")
    body = ctx.scene.cd.avatar
    rig = avatar.find_armature(body)
    if rig is None:
        raise RuntimeError("No armature")
    m = avatar.measure(ctx, body, force=True)
    g = regular.regular_shell(ctx, body, m, avatar, 0.014)
    t = lab.topology(g.data)
    if (t["connected_components"] != 1 or t["boundary_components"] != 4 or
            t["irregular_boundary_vertices"] or t["edges_over_two_faces"]):
        raise RuntimeError("Invalid starting topology: " + str(t))
    ok, message = sim.bind_to_armature(ctx, g, body)
    if not ok:
        raise RuntimeError(message)
    bone_names = {b.name for b in rig.data.bones if b.use_deform}
    deform_groups = {vg.index for vg in g.vertex_groups if vg.name in bone_names}
    weighted = sum(any(x.group in deform_groups and x.weight > 1e-5 for x in v.groups)
                   for v in g.data.vertices)
    if weighted < 0.98*len(g.data.vertices):
        raise RuntimeError(f"Insufficient skinning: {weighted}/{len(g.data.vertices)}")
    cd = ctx.scene.cd
    cd.fabric = "SOFT"
    cd.quality = 12
    cd.stiff_bend = 1.5
    cd.coll_distance = 0.004
    animate(ctx, rig, avatar, sim)
    sim.ensure_collider(ctx, body)
    cloth = sim.setup_cloth(ctx, g)
    cloth.name = "EU_MotionCloth"
    if args.profile in ("precision", "clearance"):
        cloth.settings.quality = 20
        cloth.collision_settings.collision_quality = 12
    if args.profile == "clearance":
        cloth.collision_settings.distance_min = 0.006
    parameters = {"profile":args.profile,"quality":cloth.settings.quality,
                  "collision_quality":cloth.collision_settings.collision_quality,
                  "distance_min_m":cloth.collision_settings.distance_min}
    cloth.settings.use_sewing_springs = False
    cloth.settings.shrink_min = 0.0
    vg = g.vertex_groups.new(name="EU_ShoulderSupport")
    z = avatar.z_of(m, "shoulder")
    for v in g.data.vertices:
        w = max(0.0, min(1.0, (v.co.z-(z-0.045))/0.055))
        if w > 0:
            vg.add([v.index], w, "REPLACE")
    cloth.settings.vertex_group_mass = vg.name
    cloth.settings.pin_stiffness = 15.0
    cloth.point_cache.frame_start = 1
    cloth.point_cache.frame_end = 97
    sim.add_thickness(g, 0.0012)
    sim.order_modifiers(g)
    ctx.scene.frame_set(1)
    ctx.view_layer.update()
    # Keep the live scene at frame 1; no finalization or destructive edits.
    lab.require(bpy.ops.wm.save_as_mainfile(filepath=str(out/"motion_live.blend")), "Save live scene")
    # Independent control object: identical skinning, but no cloth solver.
    # It is not a collider and is created only after saving the live file.
    control = g.copy()
    control.data = g.data.copy()
    control.name = 'EU_SkinOnlyControl'
    ctx.scene.collection.objects.link(control)
    control.cd.is_garment = False
    for mod in list(control.modifiers):
        if mod.type not in ('ARMATURE', 'SOLIDIFY'):
            control.modifiers.remove(mod)
    frames = []
    timeline = []
    worst = None
    for f in range(1,98):
        ctx.scene.frame_set(f)
        ctx.view_layer.update()
        entry = {"frame":f, **collision_report(ctx,g,body)}
        a = lab.mesh_snapshot(ctx, g)
        b = lab.mesh_snapshot(ctx, control)
        try:
            # Compare surfaces with identical display thickness, without
            # assuming vertex correspondence.
            b.calc_loop_triangles()
            bt = BVHTree.FromPolygons([v.co for v in b.vertices], [tuple(t.vertices) for t in b.loop_triangles], all_triangles=True)
            d = [bt.find_nearest(v.co)[3] for v in a.vertices]
            d = sorted(x*1000 for x in d if x is not None)
            entry['cloth_vs_skin_surface_mm'] = {'median':round(d[len(d)//2],3), 'p95':round(d[int((len(d)-1)*0.95)],3), 'max':round(d[-1],3)} if d else None
        finally:
            bpy.data.meshes.remove(a)
            bpy.data.meshes.remove(b)
        timeline.append(dict(entry))
        score = (entry['max_suspected_depth_mm'], entry['overlapping_triangle_pairs'])
        new_worst = worst is None or score > worst
        if new_worst:
            worst = score
        if f not in (1,25,49,73,97) and not new_worst:
            continue
        directory = out/f"frame_{f:03d}"
        directory.mkdir()
        try:
            lab.render(ctx,g,body,m,avatar,directory)
            entry["render_error"] = None
        except Exception as e:
            entry["render_error"] = repr(e)
        frames.append(entry)
        print("MOTION_FRAME=" + json.dumps(entry), flush=True)
    report = {"parameters":parameters,"topology":t,"weighted_vertices":weighted,"frames":frames,
              "live_file":"motion_live.blend", "timeline":timeline, "total_frames":len(timeline), "frames_with_triangle_overlap":sum(x["overlapping_triangle_pairs"]>0 for x in timeline), "frames_with_depth_over_4mm":sum(x["suspected_inside_percent"]>0 for x in timeline), "peak_cloth_vs_skin_p95_mm":max((x["cloth_vs_skin_surface_mm"]["p95"] for x in timeline if x["cloth_vs_skin_surface_mm"]), default=None),
              "limitations":"Bundled avatar, procedural poses, unbaked playback cache. Metrics are screening diagnostics."}
    (out/"report.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print("MOTION_REPORT=" + json.dumps(report),flush=True)


if __name__ == "__main__":
    main()
