"""Experimental continuous-shell T-shirt, not a production garment or sewing pattern."""
import argparse
import json
import sys
from pathlib import Path

import bpy
import bmesh
from mathutils import Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_shirts import mesh_snapshot, metrics, require


def trim(bm, point, normal):
    bmesh.ops.bisect_plane(
        bm, geom=list(bm.verts) + list(bm.edges) + list(bm.faces),
        dist=0.00001, plane_co=point, plane_no=normal,
        clear_outer=True, clear_inner=False)
    loose = [v for v in bm.verts if not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context="VERTS")


def components(vertices, neighbors):
    pending = set(vertices)
    groups = []
    while pending:
        stack = [pending.pop()]
        group = set(stack)
        while stack:
            for v in neighbors(stack.pop()):
                if v in pending:
                    pending.remove(v)
                    group.add(v)
                    stack.append(v)
        groups.append(group)
    return groups


def topology(mesh):
    bm = bmesh.new()
    try:
        bm.from_mesh(mesh)
        boundary = {v for v in bm.verts if any(e.is_boundary for e in v.link_edges)}
        groups = components(boundary, lambda v: [e.other_vert(v) for e in v.link_edges if e.is_boundary])
        return {
            "vertices": len(bm.verts), "faces": len(bm.faces),
            "connected_components": len(components(bm.verts, lambda v: [e.other_vert(v) for e in v.link_edges])),
            "boundary_components": len(groups),
            "boundary_sizes": sorted(len(g) for g in groups),
            "irregular_boundary_vertices": sum(sum(e.is_boundary for e in v.link_edges) != 2 for v in boundary),
            "edges_over_two_faces": sum(len(e.link_faces) > 2 for e in bm.edges),
        }
    finally:
        bm.free()


def shell(ctx, body, m, avatar, clearance):
    mesh = mesh_snapshot(ctx, body)
    bm = bmesh.new()
    fwd, side = avatar.basis(ctx.scene.cd.facing)
    up = Vector((0, 0, 1))
    shoulder = avatar.z_of(m, "shoulder")
    hem = avatar.z_of(m, "hip") + 0.015
    neck = max(shoulder + 0.055, min(avatar.z_of(m, "neck") + 0.005, shoulder + 0.105))
    try:
        bm.from_mesh(mesh)
        bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=0.0001)
        trim(bm, Vector((0, 0, hem)), -up)
        trim(bm, avatar.center_at(m, neck), up + fwd * 0.20)
        for role, sign in (("arm_l", 1), ("arm_r", -1)):
            limb = m["limbs"].get(role)
            if not limb:
                raise RuntimeError("Missing " + role)
            p0, p1 = Vector(limb["p0"]), Vector(limb["p1"])
            # Cut short sleeves away from the torso using a mostly lateral plane.
            outward = side * sign
            if (p1 - p0).dot(outward) < 0:
                outward = -outward
            trim(bm, p0.lerp(p1, 0.70), outward - up * 0.12)
        groups = components(bm.verts, lambda v: [e.other_vert(v) for e in v.link_edges])
        if not groups:
            raise RuntimeError("Crop produced no garment")
        main_group = max(groups, key=len)
        trash = [v for v in bm.verts if v not in main_group]
        if trash:
            bmesh.ops.delete(bm, geom=trash, context="VERTS")
        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
        # Use the original body's outward normals as a reference, including
        # near open boundaries where recalculation alone can flip a surface.
        tree = avatar.body_bvh(ctx, body)
        for v in bm.verts:
            loc, normal, _, _ = tree.find_nearest(v.co)
            if loc is not None:
                v.co += normal * clearance
        # Smooth anatomical detail, then lift only points too close to skin.
        # Retain the four openings; no hole-fill operation is used.
        interior = [v for v in bm.verts if not v.is_boundary]
        for _ in range(12):
            bmesh.ops.smooth_vert(bm, verts=interior, factor=0.45,
                                  use_axis_x=True, use_axis_y=True, use_axis_z=True)
        for v in bm.verts:
            loc, normal, _, _ = tree.find_nearest(v.co)
            if loc is not None:
                gap = (v.co - loc).dot(normal)
                if gap < clearance * 0.65:
                    v.co += normal * (clearance * 0.65 - gap)
        bm.normal_update()
        # Orient against the source body if the open shell was flipped.
        agreement = 0.0
        for v in bm.verts:
            loc, normal, _, _ = tree.find_nearest(v.co)
            if loc is not None:
                agreement += v.normal.dot(normal)
        if agreement < 0:
            bmesh.ops.reverse_faces(bm, faces=list(bm.faces))
        bm.to_mesh(mesh)
        mesh.update()
    finally:
        bm.free()
    obj = bpy.data.objects.new("EU_Continuous_TShirt", mesh)
    ctx.scene.collection.objects.link(obj)
    obj.cd.is_garment = True
    obj.cd.garment = "EU_Continuous_TShirt"
    mesh.materials.clear()
    mat = bpy.data.materials.new('EU_Matte_Cotton_Preview')
    mat.diffuse_color = (0.13, 0.31, 0.48, 1.0)
    mat.roughness = 0.9
    mesh.materials.append(mat)
    for p in mesh.polygons:
        p.material_index = 0
        p.use_smooth = True
    return obj


def render(ctx, garment, body, m, avatar, out):
    fwd, side = avatar.basis(ctx.scene.cd.facing)
    target = avatar.center_at(m, avatar.z_of(m, "shoulder") - 0.16)
    scene = bpy.data.scenes.new("ShellReview")
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.render.resolution_x = 1000
    scene.render.resolution_y = 900
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.world = bpy.data.worlds.new("ShellReviewWorld")
    scene.world.color = (0.15, 0.15, 0.15)
    s = scene.display.shading
    s.light = "STUDIO"
    s.color_type = "MATERIAL"
    s.show_shadows = True
    s.show_cavity = False
    s.show_specular_highlight = False
    s.background_type = "WORLD"
    for source, name, color in ((body, "Avatar", (0.55, 0.38, 0.28, 1)),
                                (garment, "Shirt", (0.13, 0.31, 0.48, 1))):
        mesh = mesh_snapshot(ctx, source)
        mesh.materials.clear()
        mat = bpy.data.materials.new("Review_" + name)
        mat.diffuse_color = color
        mesh.materials.append(mat)
        for p in mesh.polygons:
            p.material_index = 0
            p.use_smooth = True
        scene.collection.objects.link(bpy.data.objects.new(name, mesh))
    cam = bpy.data.objects.new("ReviewCamera", bpy.data.cameras.new("ReviewCamera"))
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam.data.type = "ORTHO"
    cam.data.ortho_scale = 1.04
    for name, direction in (("front", fwd), ("back", -fwd),
                            ("left_three_quarter", fwd + side),
                            ("right_three_quarter", fwd - side)):
        cam.location = target + direction.normalized() * 3 + Vector((0, 0, 0.12))
        cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()
        scene.render.filepath = str(out / (name + ".png"))
        require(bpy.ops.render.render(write_still=True, scene=scene.name), name)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--case", choices=("A_geometry", "B_drape", "C_loose_drape"), required=True)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args(sys.argv[sys.argv.index("--") + 1:])
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    if not bpy.app.background:
        raise RuntimeError("Use a separate background Blender process")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import clothing_design
    from clothing_design import avatar, sim
    if not hasattr(bpy.context.scene, "cd"):
        clothing_design.register()
    ctx = bpy.context
    require(bpy.ops.cd.import_character(figure="WOMAN"), "Avatar")
    body = ctx.scene.cd.avatar
    m = avatar.measure(ctx, body, force=True)
    clearance = 0.023 if args.case == "C_loose_drape" else 0.014
    g = shell(ctx, body, m, avatar, clearance)
    report = {"case": args.case, "clearance_m": clearance, "topology": topology(g.data)}
    t = report["topology"]
    valid = (t["connected_components"] == 1 and t["boundary_components"] == 4
             and t["irregular_boundary_vertices"] == 0 and t["edges_over_two_faces"] == 0)
    report["topology_pass"] = valid
    report["geometry"] = metrics(ctx, g, body, m, avatar)
    # Never run a cloth solve on a shell with unexpected openings.
    report["simulated"] = False
    if valid and args.case != "A_geometry":
        cd = ctx.scene.cd
        cd.fabric = "SOFT"
        cd.quality = 12
        cd.stiff_bend = 1.5
        cd.coll_distance = 0.004
        sim.ensure_collider(ctx, body)
        cloth = sim.setup_cloth(ctx, g)
        cloth.name = "EU_ContinuousCloth"
        cloth.settings.use_sewing_springs = False
        cloth.settings.shrink_min = 0.0
        # Pin upper shoulder support, taper to freely moving fabric below.
        z = avatar.z_of(m, "shoulder")
        vg = g.vertex_groups.new(name="EU_ShoulderSupport")
        for v in g.data.vertices:
            w = max(0.0, min(1.0, (v.co.z - (z - 0.045)) / 0.055))
            if w > 0:
                vg.add([v.index], w, "REPLACE")
        cloth.settings.vertex_group_mass = vg.name
        cloth.settings.pin_stiffness = 15.0
        ctx.scene.frame_set(1)
        for frame in range(2, 61):
            ctx.scene.frame_set(frame)
        report["draped"] = metrics(ctx, g, body, m, avatar)
        report["simulated"] = True
        # Save the evaluated result for repeatable visual review, separately
        # from any future live cloth/rigging asset.
        if not sim.freeze_garment(ctx, g):
            raise RuntimeError("Could not freeze draped garment")
    sim.add_thickness(g, 0.0012)
    ctx.view_layer.update()
    report["final"] = metrics(ctx, g, body, m, avatar)
    require(bpy.ops.wm.save_as_mainfile(filepath=str(out / "shirt.blend")), "Save")
    try:
        render(ctx, g, body, m, avatar, out)
        report["render_error"] = None
    except Exception as e:
        report["render_error"] = repr(e)
    (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("SHELL_REPORT=" + json.dumps(report), flush=True)


if __name__ == "__main__":
    main()
