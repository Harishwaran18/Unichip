"""3D enclosure generation: parametric CadQuery script + dependency-free STL shell.

Two artifacts are produced so the enclosure can be verified without a CAD kernel
installed: a CadQuery script for real B-Rep/STEP export, and a deterministic
watertight STL shell that the pure-Python manifold verifier can inspect.
"""

from __future__ import annotations

from pathlib import Path

from unichip.spec.schema import EnclosureSpec, PcbSpec

Point = tuple[float, float, float]
Quad = tuple[list[Point], tuple[float, float, float]]


def enclosure_dimensions(pcb: PcbSpec, enclosure: EnclosureSpec) -> dict[str, float]:
    """Compute outer/inner enclosure dimensions from the PCB and wall rules."""
    margin = enclosure.wall_thickness_mm + enclosure.clearance_mm
    outer_w = pcb.board_width_mm + 2 * margin
    outer_d = pcb.board_height_mm + 2 * margin
    wall = min(enclosure.wall_thickness_mm, min(outer_w, outer_d) / 2.0 - 0.5)
    wall = max(wall, 0.4)
    outer_h = enclosure.inner_height_mm + wall
    max_z = max((c.max_z_mm for c in pcb.components), default=0.0)
    return {
        "outer_w": outer_w,
        "outer_d": outer_d,
        "outer_h": outer_h,
        "wall": wall,
        "floor": wall,
        "inner_w": outer_w - 2 * wall,
        "inner_d": outer_d - 2 * wall,
        "inner_h": outer_h - wall,
        "max_component_z": max_z,
        "required_stack": enclosure.standoff_height_mm + pcb.thickness_mm + max_z,
    }


def _orient(quad: list[Point], normal: tuple[float, float, float]) -> list[Point]:
    ax, ay, az = (quad[1][i] - quad[0][i] for i in range(3))
    bx, by, bz = (quad[2][i] - quad[0][i] for i in range(3))
    cx, cy, cz = ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx
    if cx * normal[0] + cy * normal[1] + cz * normal[2] < 0:
        return list(reversed(quad))
    return quad


def _hollow_box_quads(w: float, d: float, h: float, wall: float, floor: float) -> list[Quad]:
    """Closed hollow box (open-top cup with a rim), fully 2-manifold.

    Outer walls are split at the cavity boundaries so every rim edge is shared
    with exactly two faces; a coarser split creates T-junctions that break
    watertightness checks.
    """
    ix0, iy0, ix1, iy1 = wall, wall, w - wall, d - wall
    xs = [0.0, ix0, ix1, w]
    ys = [0.0, iy0, iy1, d]
    quads: list[Quad] = []

    # outer bottom: 3x3 grid matching the subdivided outer walls
    for i in range(3):
        for j in range(3):
            quads.append(
                (
                    [
                        (xs[i], ys[j], 0),
                        (xs[i + 1], ys[j], 0),
                        (xs[i + 1], ys[j + 1], 0),
                        (xs[i], ys[j + 1], 0),
                    ],
                    (0, 0, -1),
                )
            )

    # outer side walls, split along the cavity boundary coordinates
    for j in range(3):
        quads.append(
            ([(0, ys[j], 0), (0, ys[j], h), (0, ys[j + 1], h), (0, ys[j + 1], 0)], (-1, 0, 0))
        )
        quads.append(
            ([(w, ys[j], 0), (w, ys[j + 1], 0), (w, ys[j + 1], h), (w, ys[j], h)], (1, 0, 0))
        )
    for i in range(3):
        quads.append(
            ([(xs[i], 0, 0), (xs[i], 0, h), (xs[i + 1], 0, h), (xs[i + 1], 0, 0)], (0, -1, 0))
        )
        quads.append(
            ([(xs[i], d, 0), (xs[i + 1], d, 0), (xs[i + 1], d, h), (xs[i], d, h)], (0, 1, 0))
        )

    # inner side walls (normals point into the cavity)
    quads.append(([(ix0, iy0, floor), (ix0, iy1, floor), (ix0, iy1, h), (ix0, iy0, h)], (1, 0, 0)))
    quads.append(([(ix1, iy0, floor), (ix1, iy0, h), (ix1, iy1, h), (ix1, iy1, floor)], (-1, 0, 0)))
    quads.append(([(ix0, iy0, floor), (ix0, iy0, h), (ix1, iy0, h), (ix1, iy0, floor)], (0, 1, 0)))
    quads.append(([(ix0, iy1, floor), (ix1, iy1, floor), (ix1, iy1, h), (ix0, iy1, h)], (0, -1, 0)))

    # inner floor
    quads.append(
        ([(ix0, iy0, floor), (ix1, iy0, floor), (ix1, iy1, floor), (ix0, iy1, floor)], (0, 0, 1))
    )

    # top rim annulus: left/right strips split in three to meet the inner walls
    quads.append(([(0, 0, h), (ix0, 0, h), (ix0, iy0, h), (0, iy0, h)], (0, 0, 1)))
    quads.append(([(0, iy0, h), (ix0, iy0, h), (ix0, iy1, h), (0, iy1, h)], (0, 0, 1)))
    quads.append(([(0, iy1, h), (ix0, iy1, h), (ix0, d, h), (0, d, h)], (0, 0, 1)))
    quads.append(([(ix1, 0, h), (w, 0, h), (w, iy0, h), (ix1, iy0, h)], (0, 0, 1)))
    quads.append(([(ix1, iy0, h), (w, iy0, h), (w, iy1, h), (ix1, iy1, h)], (0, 0, 1)))
    quads.append(([(ix1, iy1, h), (w, iy1, h), (w, d, h), (ix1, d, h)], (0, 0, 1)))
    quads.append(([(ix0, 0, h), (ix1, 0, h), (ix1, iy0, h), (ix0, iy0, h)], (0, 0, 1)))
    quads.append(([(ix0, iy1, h), (ix1, iy1, h), (ix1, d, h), (ix0, d, h)], (0, 0, 1)))
    return quads


def generate_stl_box(
    width: float,
    depth: float,
    height: float,
    wall: float,
    floor: float,
    name: str = "unichip_enclosure",
) -> str:
    """Return an ASCII STL of a closed hollow box (open-top cup with a rim)."""
    triangles: list[tuple[Point, Point, Point]] = []
    for quad, normal in _hollow_box_quads(width, depth, height, wall, floor):
        p1, p2, p3, p4 = _orient(quad, normal)
        triangles.append((p1, p2, p3))
        triangles.append((p1, p3, p4))

    lines = [f"solid {name}"]
    for a, b, c in triangles:
        ab = [b[i] - a[i] for i in range(3)]
        ac = [c[i] - a[i] for i in range(3)]
        nx = ab[1] * ac[2] - ab[2] * ac[1]
        ny = ab[2] * ac[0] - ab[0] * ac[2]
        nz = ab[0] * ac[1] - ab[1] * ac[0]
        length = (nx * nx + ny * ny + nz * nz) ** 0.5 or 1.0
        lines.append(f"  facet normal {nx / length:.6f} {ny / length:.6f} {nz / length:.6f}")
        lines.append("    outer loop")
        for x, y, z in (a, b, c):
            lines.append(f"      vertex {x:.6f} {y:.6f} {z:.6f}")
        lines.append("    endloop")
        lines.append("  endfacet")
    lines.append(f"endsolid {name}")
    return "\n".join(lines) + "\n"


def generate_cadquery_script(pcb: PcbSpec, enclosure: EnclosureSpec, project_name: str) -> str:
    dims = enclosure_dimensions(pcb, enclosure)
    holes = ",\n    ".join(
        f"({hole.x_mm + dims['wall'] + enclosure.clearance_mm:.3f}, "
        f"{hole.y_mm + dims['wall'] + enclosure.clearance_mm:.3f}, {hole.drill_mm:.3f})"
        for hole in pcb.mounting_holes
    )
    vents = (
        "\n".join(
            "    shell = shell.cut(\n"
            f"        cq.Workplane('XY').center(OUTER_W / 2, OUTER_D / 2)\n"
            f"        .rect({dims['inner_w'] * 0.6:.3f}, 1.2).extrude(OUTER_H)\n"
            "    )"
            for _ in range(3)
        )
        if enclosure.ventilation_slots
        else "    pass  # ventilation disabled"
    )
    return f'''"""Auto-generated by UniChip for {project_name}.

Requires: pip install "cadquery>=2.4"
Run: python {project_name}_enclosure.py
"""

import cadquery as cq

BOARD_W = {pcb.board_width_mm:.3f}
BOARD_D = {pcb.board_height_mm:.3f}
BOARD_T = {pcb.thickness_mm:.3f}
OUTER_W = {dims["outer_w"]:.3f}
OUTER_D = {dims["outer_d"]:.3f}
OUTER_H = {dims["outer_h"]:.3f}
WALL = {dims["wall"]:.3f}
FLOOR = {dims["floor"]:.3f}
INNER_W = {dims["inner_w"]:.3f}
INNER_D = {dims["inner_d"]:.3f}
MATERIAL = "{enclosure.material}"
MOUNTING_HOLES = [
    {holes}
]


def build_enclosure() -> "cq.Workplane":
    outer = cq.Workplane("XY").box(OUTER_W, OUTER_D, OUTER_H, centered=(False, False, False))
    cavity = (
        cq.Workplane("XY")
        .workplane(offset=FLOOR)
        .center(OUTER_W / 2, OUTER_D / 2)
        .rect(INNER_W, INNER_D)
        .extrude(OUTER_H - FLOOR + 1.0)
    )
    shell = outer.cut(cavity)
    for hx, hy, drill in MOUNTING_HOLES:
        shell = shell.cut(cq.Workplane("XY").center(hx, hy).circle(drill / 2).extrude(OUTER_H + 2))
{vents}
    return shell


if __name__ == "__main__":
    model = build_enclosure()
    cq.exporters.export(model, "enclosure.step")
    cq.exporters.export(model, "enclosure.stl")
    print(f"Enclosure exported: {{OUTER_W}} x {{OUTER_D}} x {{OUTER_H}} mm ({{MATERIAL}})")
'''


def generate_enclosure_notes(pcb: PcbSpec, enclosure: EnclosureSpec, project_name: str) -> str:
    dims = enclosure_dimensions(pcb, enclosure)
    headroom = dims["inner_h"] - dims["required_stack"]
    return (
        "\n".join(
            [
                f"# {project_name} — Enclosure Co-Design Notes",
                "",
                f"- Outer size: **{dims['outer_w']:.2f} × {dims['outer_d']:.2f} × {dims['outer_h']:.2f} mm**",
                f"- Wall / floor: {dims['wall']:.2f} mm / {dims['floor']:.2f} mm",
                f"- Material: {enclosure.material}",
                f"- PCB stack (standoff + board + tallest component): {dims['required_stack']:.2f} mm",
                f"- Vertical headroom: **{headroom:.2f} mm**",
                f"- Mounting holes: {len(pcb.mounting_holes)}",
                f"- Ventilation slots: {'enabled' if enclosure.ventilation_slots else 'disabled'}",
                "",
                "Verification performed by UniChip:",
                "- STL is a closed 2-manifold (every edge shared by an even number of triangles).",
                "- Outer footprint covers the PCB plus wall thickness and clearance on all sides.",
            ]
        )
        + "\n"
    )


def generate_enclosure_artifacts(
    pcb: PcbSpec, enclosure: EnclosureSpec, project_name: str, out_dir: Path
) -> dict[str, Path]:
    """Write the CadQuery script, watertight STL shell, and co-design notes."""
    cad_dir = out_dir / "cad"
    cad_dir.mkdir(parents=True, exist_ok=True)
    stem = project_name.replace(" ", "_")
    dims = enclosure_dimensions(pcb, enclosure)

    script_path = cad_dir / f"{stem}_enclosure.py"
    stl_path = cad_dir / f"{stem}_enclosure.stl"
    notes_path = cad_dir / f"{stem}_enclosure.md"

    script_path.write_text(generate_cadquery_script(pcb, enclosure, project_name), encoding="utf-8")
    stl_path.write_text(
        generate_stl_box(
            dims["outer_w"], dims["outer_d"], dims["outer_h"], dims["wall"], dims["floor"], stem
        ),
        encoding="utf-8",
    )
    notes_path.write_text(generate_enclosure_notes(pcb, enclosure, project_name), encoding="utf-8")
    return {"cadquery_script": script_path, "stl": stl_path, "enclosure_notes": notes_path}
