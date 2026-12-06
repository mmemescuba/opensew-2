"""Automated fitting lab using the existing OpenSew operators.

Run from the repository root with Blender (tested upstream on Blender 5.2):
  blender --background --factory-startup --python-exit-code 1 --python tools/quick_garment.py -- --output shirt.blend --finalize

The default is a fresh bundled fitting avatar and a T-shirt. No input scene is
modified. Without --finalize the cloth modifier remains live; Blender's
temporary simulation cache may need to be recalculated after reopening.
--finalize freezes the fitted shape using OpenSew's existing finalize operator.
--preview saves the fresh arranged panels before sewing, for live inspection in Blender.
This is a Blender fitting test, not an Unreal Chaos Cloth asset.
"""
import argparse
import json
import sys
import time
from pathlib import Path

import bpy

PRESETS = ("TSHIRT", "TANK", "SKIRT", "TROUSERS", "JUMPSUIT", "DRESS", "JACKET", "HOODIE")


def require_finished(result, label):
    if "FINISHED" not in result:
        raise RuntimeError(f"{label} did not finish: {result}")


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--figure", choices=("WOMAN", "MAN"), default="WOMAN")
    parser.add_argument("--garment", choices=PRESETS, default="TSHIRT")
    parser.add_argument("--fit", type=float, default=0.10)
    parser.add_argument("--fabric", choices=("CRISP", "SOFT", "STIFF", "LIGHT"), default=None)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--finalize", action="store_true")
    mode.add_argument("--preview", action="store_true", help="Save before sewing for interactive playback")
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    if not -0.1 <= args.fit <= 1.0:
        parser.error("--fit must be between -0.1 and 1.0")
    args.output = args.output.expanduser().resolve()
    if args.output.suffix.lower() != ".blend":
        parser.error("--output must end in .blend")
    if args.output.exists():
        parser.error("Output already exists; choose a new filename")
    return args


def fit_report(context, garment, avatar):
    # Same nearest-surface normal heuristic as upstream tests/test_presets.py.
    # This is a screening diagnostic, not proof of collision-free geometry.
    bvh = avatar.body_bvh(context)
    evaluated = garment.evaluated_get(context.evaluated_depsgraph_get())
    mesh = evaluated.to_mesh()
    try:
        if not len(mesh.vertices):
            raise RuntimeError("Evaluated garment has no vertices")
        inside = 0
        for vert in mesh.vertices:
            point = evaluated.matrix_world @ vert.co
            loc, normal, _, _ = bvh.find_nearest(point)
            if loc is not None and (point - loc).dot(normal) < -0.004:
                inside += 1
        return {"vertices": len(mesh.vertices), "suspected_inside_vertices": inside,
                "suspected_inside_percent": round(100 * inside / len(mesh.vertices), 2),
                "tolerance_m": 0.004}
    finally:
        evaluated.to_mesh_clear()


def main():
    if not bpy.app.background:
        raise RuntimeError("Run in Blender background mode to avoid modifying your open scene")
    args = arguments()
    t = time.monotonic()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import clothing_design
    from clothing_design import avatar, build
    if not hasattr(bpy.context.scene, "cd"):
        clothing_design.register()
    ctx = bpy.context
    require_finished(bpy.ops.cd.import_character(figure=args.figure), "Import avatar")
    ctx.scene.cd.fabric = args.fabric or ("SOFT" if args.garment in ("TSHIRT", "TANK") else "CRISP")
    require_finished(bpy.ops.cd.add_garment(preset=args.garment, fit=args.fit), "Draft garment")
    garment = build.garment_object(ctx, create=False)
    if garment is None or not len(garment.data.vertices):
        raise RuntimeError("No garment mesh was created")
    if args.preview:
        report = {"vertices": len(garment.data.vertices), "simulation_pending": True}
        print("Fresh garment arranged; sew interactively in Blender", flush=True)
    else:
        print("Garment drafted; starting sewing and settling", flush=True)
        require_finished(bpy.ops.cd.sew(all_garments=False), "Sew and settle")
        report = fit_report(ctx, garment, avatar)
    report.update(garment=args.garment, figure=args.figure, fit=args.fit,
                  fabric=ctx.scene.cd.fabric, finalized=args.finalize, preview=args.preview,
                  frame=ctx.scene.frame_current)
    if args.finalize:
        require_finished(bpy.ops.cd.finalize(), "Finalize")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if args.output.exists():
        raise FileExistsError(args.output)
    require_finished(bpy.ops.wm.save_as_mainfile(filepath=str(args.output)), "Save blend")
    report.update(output=str(args.output), elapsed_seconds=round(time.monotonic() - t, 2))
    print("CLOTHING_LAB_REPORT=" + json.dumps(report), flush=True)


if __name__ == "__main__":
    main()
