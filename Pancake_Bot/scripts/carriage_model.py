"""Make the X carriage's 3D model for the HMI from the ME team's assembly STLs, and check its clear travel.

  pip install trimesh fast-simplification            # only needed when the carriage CAD changes
  python scripts/carriage_model.py ~/Downloads/asm20             # writes pancakebot/hmi/static/models/x_carriage.glb
  python scripts/carriage_model.py ~/Downloads/asm20 --travel    # also: clear travel against the frame's CAD

The STLs share one frame (their README): origin on the X beam's centreline, +X along the beam, +Y toward the
back, +Z up, mm. The GLB keeps that origin (glTF is Y-up). The beam and belt are left out: the frame CAD has them.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "pancakebot" / "hmi" / "static" / "models"
OUT = MODELS / "x_carriage.glb"
FRAME = MODELS / "prototype_nov30.glb"
CARRIAGE, BEAM_Z = (189.15, 214.9), 40.4      # carriage centre (mid-travel) and beam centre in the frame CAD, mm
SHAFT_Z = -148.0                              # pump motor shaft: along Y at x = 0
KEEP = 0.06                                   # fraction of triangles kept (the STLs are ~0.6 mm meshes)

# part: (colour, metalness, roughness, opacity)
PRINT_RED, PRINT_BLUE, PRINT_GOLD = 0xb8342c, 0x2f5d9c, 0xc98d2e
STEEL = (0x8d99a6, 0.6, 0.35, 1.0)
PARTS = {
    "slider": (PRINT_RED, 0.0, 0.55, 1.0), "wheel_bar_L": (PRINT_RED, 0.0, 0.55, 1.0),
    "wheel_bar_R": (PRINT_RED, 0.0, 0.55, 1.0), "wheels": (0xe9e9e4, 0.0, 0.35, 1.0),
    "wheel_bearings": STEEL, "wheel_hardware": STEEL,
    "hanger_FRONT": (PRINT_BLUE, 0.0, 0.55, 1.0), "hanger_REAR_UPPER": (PRINT_BLUE, 0.0, 0.55, 1.0),
    "hanger_REAR_LOWER": (PRINT_BLUE, 0.0, 0.55, 1.0), "nema17_motor": (0x1d1e21, 0.2, 0.4, 1.0),
    "pump_body": (0x3c4550, 0.0, 0.55, 1.0), "pump_clamp_ring": (0xc27b3c, 0.0, 0.5, 1.0),
    "pump_lid": (0xb9c4cc, 0.0, 0.2, 0.35), "pump_carrier_GT2": (0xe2e4e7, 0.0, 0.4, 1.0),
    "pump_608_bearings": STEEL, "pump_tube": (0xe6d6a8, 0.0, 0.45, 0.85),
    "bottle_holder": (PRINT_GOLD, 0.0, 0.55, 1.0), "bottle_125mm": (0xdfe9f3, 0.0, 0.1, 0.28),
    "tube_inlet": (0xe6d6a8, 0.0, 0.45, 0.85), "nozzle_steel_tube": STEEL,
    "screws_pump_M3x50": STEEL, "screws_M3_misc": STEEL, "screws_hanger_joints": STEEL,
}
ROTOR = ("pump_carrier_GT2", "pump_608_bearings")      # turn with the pump shaft


def load(asm: Path, name: str):
    import trimesh
    m = trimesh.load(asm / f"{name}.stl")
    m.metadata.clear()                                  # no STL header in the GLB
    return m


def decimate(m, keep: float):
    import fast_simplification
    import trimesh
    target = max(300, int(len(m.faces) * keep))
    v, f = fast_simplification.simplify(m.vertices, m.faces, target_reduction=1 - target / len(m.faces))
    return trimesh.Trimesh(v, f)


def material(name, colour, metal, rough, opacity):
    from trimesh.visual.material import PBRMaterial
    rgba = [((colour >> s) & 255) / 255 for s in (16, 8, 0)] + [opacity]
    return PBRMaterial(name=name, baseColorFactor=rgba, metallicFactor=metal, roughnessFactor=rough,
                       alphaMode="BLEND" if opacity < 1 else "OPAQUE")


def build(asm: Path) -> None:
    import trimesh
    to_gltf = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]], float)   # (x, y, z) -> (x, z, -y)
    scene = trimesh.Scene()
    scene.graph.update(frame_from=scene.graph.base_frame, frame_to="rotor",
                       matrix=trimesh.transformations.translation_matrix([0, SHAFT_Z, 0]))
    tris = 0
    for name, look in PARTS.items():
        m = decimate(load(asm, name), KEEP)
        m.apply_transform(to_gltf)
        if name in ROTOR:
            m.apply_translation([0, -SHAFT_Z, 0])        # rotor parts sit on the shaft axis
        m.visual = trimesh.visual.TextureVisuals(material=material(name, *look))
        scene.add_geometry(m, node_name=name, geom_name=name, parent_node_name="rotor" if name in ROTOR else None)
        tris += len(m.faces)
    # The batter in the bottle: the bottle's own shape, 6 % narrower, base at the node's origin. The app sets
    # its height (scale y: 1 = the bottle's 125 mm) and position.
    b = decimate(load(asm, "bottle_125mm"), KEEP)
    b.apply_transform(to_gltf)
    lo, hi = b.bounds
    c = (lo + hi) / 2
    b.apply_translation([-c[0], -lo[1], -c[2]])
    b.apply_scale([0.94, 1 / (hi[1] - lo[1]), 0.94])
    b.visual = trimesh.visual.TextureVisuals(material=material("batter", 0xd9c08c, 0.0, 0.7, 1.0))
    scene.add_geometry(b, node_name="batter", geom_name="batter",
                       transform=trimesh.transformations.translation_matrix([c[0], lo[1], c[2]]))
    OUT.write_bytes(scene.export(file_type="glb"))
    print(f"{OUT.relative_to(ROOT)}: {tris + len(b.faces)} triangles, {OUT.stat().st_size / 1e6:.2f} MB")


def travel(asm: Path) -> None:
    """Clear travel of the carriage from the middle, in 1 mm steps: carriage vs the frame (it moves in X and Y)
    and vs the rest of the gantry (it moves in X). Parts touch when they share a 1 mm voxel of their surfaces."""
    import trimesh
    frame = trimesh.load(FRAME, force="scene")

    def frame_part(n):
        T, g = frame.graph[n]
        m = frame.geometry[g].copy()
        m.apply_transform(T)
        v = m.vertices
        m.vertices = np.c_[v[:, 0], -v[:, 2], v[:, 1]]  # glTF -> CAD (x, y back, z up)
        return m

    def voxels(m):
        p, _ = trimesh.sample.sample_surface(m, max(int(m.area / 0.16), 1000))
        return np.unique(np.floor(np.vstack([p, m.vertices])).astype(np.int64), axis=0)

    key = lambda v: ((v[:, 0] + 1000) * 4000 + (v[:, 1] + 1000)) * 4000 + (v[:, 2] + 1000)

    def table(names):
        ks = [np.unique(key(voxels(frame_part(n)))) for n in names]
        k, lab = np.concatenate(ks), np.concatenate([np.full(len(k), i) for i, k in enumerate(ks)])
        o = np.argsort(k)
        return k[o], lab[o], names

    static = table(["rails", "posts", "gussets", "brackets", "leg_tubes", "leg_pins", "leg_pads", "y_motor_holders",
                    "caps", "y_motors", "y_shafts", "y_pulleys", "y_belts"])
    gantry = table(["y_carriage_left", "y_carriage_right", "x_motor", "x_shaft", "x_pulleys"])   # beam: it rides on it
    names = list(PARTS)
    vox = []
    for n in names:
        m = load(asm, n)
        m.apply_translation([CARRIAGE[0], CARRIAGE[1], BEAM_Z])
        vox.append(voxels(m))
    cv, cl = np.vstack(vox), np.concatenate([np.full(len(v), i) for i, v in enumerate(vox)])

    def hits(tab, d):
        k = key(cv + d)
        kk, ll, tn = tab
        i = np.clip(np.searchsorted(kk, k), 0, len(kk) - 1)
        m = kk[i] == k
        return sorted({f"{names[a]} / {tn[b]}" for a, b in zip(cl[m], ll[i[m]])})

    clash = lambda dx, dy: hits(static, np.array([dx, dy, 0])) + hits(gantry, np.array([dx, 0, 0]))
    assert not clash(0, 0), clash(0, 0)
    lim = {}
    for axis, sign in (("x", -1), ("x", 1), ("y", -1), ("y", 1)):
        for d in range(1, 300):
            h = clash(sign * d, 0) if axis == "x" else clash(0, sign * d)
            if h:
                lim[axis, sign] = sign * (d - 1)
                print(f"{axis} {'+' if sign > 0 else '-'}: clear to {sign * (d - 1):+d} mm, then {', '.join(h[:3])}")
                break
    x0, x1 = -(-lim["x", -1] // 5 * 5), lim["x", 1] // 5 * 5
    y0, y1 = max(-145, -(-lim["y", -1] // 5 * 5)), min(145, lim["y", 1] // 5 * 5)   # the gantry stops at +-145
    bad = [(dx, dy) for dx in range(x0, x1 + 1, 5) for dy in range(y0, y1 + 1, 5) if clash(dx, dy)]
    print(f"clear travel in 5 mm steps: X {x0:+d}..{x1:+d}, Y {y0:+d}..{y1:+d} mm"
          + (f"; but {len(bad)} clashes inside it, e.g. {bad[:3]}" if bad else " (checked every 5 mm inside)"))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("assembly", type=Path, help="folder with the assembly's STLs (one per part)")
    ap.add_argument("--travel", action="store_true", help="also check the clear travel against the frame CAD")
    a = ap.parse_args()
    build(a.assembly)
    if a.travel:
        travel(a.assembly)
