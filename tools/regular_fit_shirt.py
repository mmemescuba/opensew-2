"""Regular-fit torso envelope experiment using the verified continuous shell.

Preserves the four openings and runs the original topology and collision checks.
The envelope is a geometric starting shape, not a calibrated cotton material.
"""
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
import continuous_shirt as lab

_original_shell = lab.shell
_original_metrics = lab.metrics


def smoothstep(x):
    x = max(0.0, min(1.0, x))
    return x*x*(3.0-2.0*x)


def regular_shell(ctx, body, m, avatar, clearance):
    g = _original_shell(ctx, body, m, avatar, clearance)
    fwd, side = avatar.basis(ctx.scene.cd.facing)
    shoulder = avatar.z_of(m, "shoulder")
    hem = avatar.z_of(m, "hip") + 0.015
    chest = avatar.z_of(m, "chest")
    waist = avatar.z_of(m, "waist")
    # A garment bridges concavities instead of reproducing each body contour.
    # Measure broad torso sections, never the masked upper arm region.
    top = min(shoulder - 0.12, max(chest, waist + 0.08))
    zs = [hem + (top - hem)*i/24 for i in range(25)]
    extra = 0.018 if clearance < 0.02 else 0.035
    def widest(theta):
        return max(avatar.radius_at(m, z, theta) for z in zs)
    half_width = max(widest(math.pi/2), widest(3*math.pi/2)) + extra
    front_depth = widest(0.0) + extra
    back_depth = widest(math.pi) + extra
    # A rounded rectangular cross-section flattens the front/back across the
    # torso, allowing a normal shirt to span the chest and hang at the waist.
    exponent = 2.55
    changed = 0
    for v in g.data.vertices:
        p = v.co
        center = avatar.center_at(m, p.z)
        delta = p - center
        x, y = delta.dot(side), delta.dot(fwd)
        radius = math.hypot(x, y)
        if radius < 1e-8:
            continue
        # Protect neckline, sleeve openings and the shoulder-to-arm transition.
        vertical = smoothstep((shoulder - 0.055 - p.z) / 0.105)
        lateral = 1.0 - smoothstep((abs(x) - half_width*0.96) / 0.065)
        w = vertical*lateral
        if w <= 1e-6:
            continue
        depth = front_depth if y >= 0 else back_depth
        ux, uy = x/radius, y/radius
        target = ((abs(ux)/half_width)**exponent +
                  (abs(uy)/depth)**exponent)**(-1.0/exponent)
        amount = max(0.0, target-radius)*w
        if amount > 1e-6:
            v.co += (side*ux + fwd*uy)*amount
            changed += 1
    g.data.update()
    # Smooth the new surface while preserving its neckline and cuffs.
    # A few passes on the existing mesh avoid changing vertex IDs or topology.
    import bmesh
    bm = bmesh.new()
    bm.from_mesh(g.data)
    interior = [v for v in bm.verts if not v.is_boundary and v.co.z < shoulder-0.065]
    for _ in range(8):
        bmesh.ops.smooth_vert(bm, verts=interior, factor=0.35,
                              use_axis_x=True, use_axis_y=True, use_axis_z=True)
    tree = avatar.body_bvh(ctx, body)
    for v in bm.verts:
        loc, normal, _, _ = tree.find_nearest(v.co)
        if loc is not None:
            gap = (v.co-loc).dot(normal)
            if gap < 0.007:
                v.co += normal*(0.007-gap)
    bm.normal_update()
    bm.to_mesh(g.data)
    bm.free()
    g.data.update()
    g["EU_fit_method"] = "rounded_torso_envelope"
    g["EU_changed_vertices"] = changed
    print("ENVELOPE dimensions:", half_width, front_depth, back_depth,
          "modified vertices:", changed, flush=True)
    return g


def expanded_metrics(ctx, garment, body, measured, avatar):
    report = _original_metrics(ctx, garment, body, measured, avatar)
    mesh = lab.mesh_snapshot(ctx, garment)
    try:
        tree = avatar.body_bvh(ctx, body)
        fwd, side = avatar.basis(ctx.scene.cd.facing)
        for label in ("chest", "waist"):
            z = avatar.z_of(measured, label)
            vals = []
            for v in mesh.vertices:
                p = v.co
                d = p-avatar.center_at(measured, p.z)
                if abs(p.z-z) > 0.025 or d.dot(fwd) <= 0 or abs(d.dot(side)) > 0.09:
                    continue
                loc, normal, _, dist = tree.find_nearest(p)
                if loc is not None:
                    vals.append(float(dist)*1000)
            vals.sort()
            report[label+"_front_clearance_mm"] = {
                "samples": len(vals),
                "median": round(vals[len(vals)//2], 2) if vals else None,
                "min": round(vals[0], 2) if vals else None,
            }
        return report
    finally:
        bpy.data.meshes.remove(mesh)


lab.shell = regular_shell
lab.metrics = expanded_metrics
if __name__ == "__main__":
    lab.main()
