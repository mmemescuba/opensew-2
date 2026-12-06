"""Compare T-shirt fitting candidates. Run one candidate per Blender process."""
import argparse
import json
import math
import sys
import time
from pathlib import Path

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

CASES = {
    "A_baseline": (1.0, 0.040, False),
    "B_shoulders": (1.15, 0.055, False),
    "C_physics": (1.0, 0.040, True),
    "D_combined": (1.15, 0.055, True),
}


def require(result, label):
    if "FINISHED" not in result:
        raise RuntimeError(f"{label}: {result}")


def mesh_snapshot(ctx, obj):
    dg = ctx.evaluated_depsgraph_get()
    ev = obj.evaluated_get(dg)
    mesh = bpy.data.meshes.new_from_object(ev, depsgraph=dg)
    mesh.transform(ev.matrix_world)
    return mesh


def metrics(ctx, garment, body, measured, avatar):
    cloth = mesh_snapshot(ctx, garment)
    skin = mesh_snapshot(ctx, body)
    try:
        cloth.calc_loop_triangles()
        skin.calc_loop_triangles()
        gtree = BVHTree.FromPolygons([v.co for v in cloth.vertices],
                                   [tuple(t.vertices) for t in cloth.loop_triangles],
                                   all_triangles=True)
        btree = BVHTree.FromPolygons([v.co for v in skin.vertices],
                                   [tuple(t.vertices) for t in skin.loop_triangles],
                                   all_triangles=True)
        counts = {"total": len(cloth.vertices), "inside_over_4mm": 0,
                  "max_suspected_depth_mm": 0.0}
        for v in cloth.vertices:
            loc, normal, _, _ = btree.find_nearest(v.co)
            if loc is None:
                continue
            depth = -(v.co - loc).dot(normal)
            if depth > 0.004:
                counts["inside_over_4mm"] += 1
                counts["max_suspected_depth_mm"] = max(counts["max_suspected_depth_mm"], depth * 1000)
        counts["inside_percent"] = round(100 * counts["inside_over_4mm"] / max(1, counts["total"]), 3)
        counts["max_suspected_depth_mm"] = round(counts["max_suspected_depth_mm"], 2)
        # Coverage probe on the upward-facing skin close to each shoulder joint.
        # Not a proof of coverage: normal rays can miss folds or hit nearby cloth.
        fwd, side = avatar.basis(ctx.scene.cd.facing)
        shoulder = {}
        for key in ("arm_l", "arm_r"):
            limb = measured.get("limbs", {}).get(key)
            if not limb:
                shoulder[key] = {"status": "missing_landmark"}
                continue
            p = Vector(limb["p0"])
            hits = samples = 0
            for v in skin.vertices:
                delta = v.co - p
                if not (-0.025 <= delta.z <= 0.10 and
                        abs(delta.dot(side)) <= 0.055 and
                        abs(delta.dot(fwd)) <= 0.075 and v.normal.z >= 0.35):
                    continue
                samples += 1
                normal = v.normal.normalized()
                loc, _, _, _ = gtree.ray_cast(v.co - normal * 0.003, normal, 0.075)
                hits += int(loc is not None)
            shoulder[key] = {"sample_count": samples, "covered_ray_count": hits,
                             "coverage_proxy_percent": round(100 * hits / samples, 2) if samples else None}
        counts["shoulder_coverage_proxy"] = shoulder
        return counts
    finally:
        bpy.data.meshes.remove(cloth)
        bpy.data.meshes.remove(skin)


def render_views(ctx, garment, body, measured, avatar, out):
    # Render separate evaluated snapshots; never change the actual fitted asset.
    facing = ctx.scene.cd.facing
    fwd, side = avatar.basis(facing)
    z = avatar.z_of(measured, "shoulder") - 0.12
    target = avatar.center_at(measured, z)
    scene = bpy.data.scenes.new("FitReview")
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.render.resolution_x = 960
    scene.render.resolution_y = 800
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.film_transparent = False
    shading = scene.display.shading
    shading.light = "STUDIO"
    shading.color_type = "MATERIAL"
    shading.show_shadows = True
    shading.show_cavity = True
    shading.cavity_type = "BOTH"
    shading.background_type = "WORLD"
    scene.world = bpy.data.worlds.new("ReviewWorld")
    scene.world.color = (0.13, 0.13, 0.13)
    for source, name, rgba in ((body, "Avatar", (0.55, 0.38, 0.28, 1)),
                               (garment, "Shirt", (0.12, 0.32, 0.52, 1))):
        mesh = mesh_snapshot(ctx, source)
        mesh.materials.clear()
        mat = bpy.data.materials.new("Review_" + name)
        mat.diffuse_color = rgba
        mesh.materials.append(mat)
        for face in mesh.polygons:
            face.material_index = 0
            face.use_smooth = True
        obj = bpy.data.objects.new(name, mesh)
        scene.collection.objects.link(obj)
    cam_data = bpy.data.cameras.new("ReviewCamera")
    cam = bpy.data.objects.new("ReviewCamera", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam_data.type = "ORTHO"
    cam_data.ortho_scale = 0.95
    for name, direction in (("front", fwd), ("back", -fwd), ("three_quarter", fwd + side * 0.85)):
        cam.location = target + direction.normalized() * 3 + Vector((0, 0, 0.13))
        cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()
        scene.render.filepath = str(out / (name + ".png"))
        require(bpy.ops.render.render(write_still=True, scene=scene.name), "Render " + name)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", choices=CASES, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    if not bpy.app.background:
        raise RuntimeError("Use Blender background mode")
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    start = time.monotonic()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import clothing_design
    from clothing_design import avatar, build, library
    if not hasattr(bpy.context.scene, "cd"):
        clothing_design.register()
    ctx = bpy.context
    require(bpy.ops.cd.import_character(figure="WOMAN"), "Import avatar")
    body = ctx.scene.cd.avatar
    measured = avatar.measure(ctx, body, force=True)
    ext, shelf, physics = CASES[args.case]
    cd = ctx.scene.cd
    cd.fabric = "SOFT"
    if physics:
        cd.quality = 12
        cd.stiff_bend = 2.0
        cd.coll_distance = 0.005
        cd.stitch_frames = 35
        cd.settle_frames = 80
    # Preserve original drafting equations and seam matching. The existing
    # shoulder-width clamp may limit the requested extension; record actual width.
    draft = library._draft_top
    actual = {}
    def adjusted(m, fit, sleeveless=False, sh_ext=1.0):
        d = draft(m, fit, sleeveless=sleeveless, sh_ext=sh_ext * ext)
        actual.update(shoulder_half_width_m=d["sh_x"], armhole_length_m=d["armhole"])
        return d
    library._draft_top = adjusted
    library.SHELF = shelf
    try:
        require(bpy.ops.cd.add_garment(preset="TSHIRT", fit=0.10), "Draft")
    finally:
        library._draft_top = draft
        library.SHELF = 0.040
    g = build.garment_object(ctx, create=False)
    if g is None:
        raise RuntimeError("No garment")
    require(bpy.ops.cd.sew(all_garments=False), "Sew and settle")
    before = metrics(ctx, g, body, measured, avatar)
    require(bpy.ops.cd.finalize(), "Finalize")
    ctx.view_layer.update()
    after = metrics(ctx, g, body, measured, avatar)
    require(bpy.ops.wm.save_as_mainfile(filepath=str(out / "shirt.blend")), "Save")
    result = {"case": args.case, "fit": 0.10, "shoulder_extension_factor": ext,
              "shoulder_shelf_m": shelf, "quality": cd.quality,
              "bend": cd.stiff_bend, "collision_distance_m": cd.coll_distance,
              "stitch_frames": cd.stitch_frames, "settle_frames": cd.settle_frames,
              "draft": actual, "before_finalize": before, "after_finalize": after,
              "render_error": None}
    try:
        render_views(ctx, g, body, measured, avatar, out)
    except Exception as e:
        result["render_error"] = repr(e)
        print("Review render failed:", repr(e), flush=True)
    result["elapsed_seconds"] = round(time.monotonic() - start, 2)
    (out / "report.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print("CLOTHING_COMPARISON=" + json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
