"""3D CAD verification adapters: CadQuery runner + pure-Python STL manifold & clearance verifier."""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

from unichip.adapters.base import Diagnostic, VerificationResult, run_tool_command
from unichip.generators.cad3d import enclosure_dimensions
from unichip.spec.physics import mesh_volume_mm3, relative_error, shell_volume_mm3
from unichip.spec.schema import EnclosureSpec, PcbSpec


def verify_stl_watertight(stl_path: Path) -> tuple[bool, dict[str, float | int], str]:
    """Parse an ASCII STL file and verify edge-manifold watertightness and bounding box."""
    if not stl_path.exists():
        return False, {}, f"STL file not found: {stl_path}"

    vertices: list[tuple[float, float, float]] = []
    triangles: list[
        tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]
    ] = []
    current_tri: list[tuple[float, float, float]] = []

    for raw_line in stl_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if line.startswith("vertex "):
            parts = line.split()
            if len(parts) == 4:
                pt = (
                    round(float(parts[1]), 5),
                    round(float(parts[2]), 5),
                    round(float(parts[3]), 5),
                )
                current_tri.append(pt)
                vertices.append(pt)
                if len(current_tri) == 3:
                    triangles.append((current_tri[0], current_tri[1], current_tri[2]))
                    current_tri = []

    if not triangles:
        return False, {"triangles": 0}, "STL contains zero triangles."

    # In a closed watertight 2-manifold mesh, every undirected edge belongs to an even number (>=2) of triangles
    edge_counts: Counter[tuple[tuple[float, float, float], tuple[float, float, float]]] = Counter()
    for a, b, c in triangles:
        for u, v in ((a, b), (b, c), (c, a)):
            edge = (u, v) if u <= v else (v, u)
            edge_counts[edge] += 1

    boundary_edges = sum(1 for count in edge_counts.values() if count % 2 != 0)
    xs = [v[0] for v in vertices]
    ys = [v[1] for v in vertices]
    zs = [v[2] for v in vertices]
    metrics: dict[str, float | int] = {
        "triangles": len(triangles),
        "boundary_edges": boundary_edges,
        "size_x_mm": round(max(xs) - min(xs), 3),
        "size_y_mm": round(max(ys) - min(ys), 3),
        "size_z_mm": round(max(zs) - min(zs), 3),
        "volume_mm3": round(abs(mesh_volume_mm3(triangles)), 3),
    }
    if boundary_edges > 0:
        return False, metrics, f"Mesh is not watertight ({boundary_edges} open boundary edges)."
    return True, metrics, "Watertight manifold verified."


class Cad3DVerifier:
    """Verify generated 3D enclosure geometry & PCB mechanical clearances."""

    def verify(
        self,
        stl_path: Path,
        pcb: PcbSpec | None = None,
        enclosure: EnclosureSpec | None = None,
    ) -> VerificationResult:
        diagnostics: list[Diagnostic] = []
        ok, metrics, msg = verify_stl_watertight(stl_path)
        if not ok:
            diagnostics.append(
                Diagnostic(
                    severity="error",
                    stage="cad3d",
                    code="CAD001",
                    file=str(stl_path),
                    message=msg,
                )
            )
        elif pcb is not None and enclosure is not None:
            min_outer_x = pcb.board_width_mm + 2 * (
                enclosure.wall_thickness_mm + enclosure.clearance_mm
            )
            min_outer_y = pcb.board_height_mm + 2 * (
                enclosure.wall_thickness_mm + enclosure.clearance_mm
            )
            if (
                metrics["size_x_mm"] + 1e-3 < min_outer_x
                or metrics["size_y_mm"] + 1e-3 < min_outer_y
            ):
                diagnostics.append(
                    Diagnostic(
                        severity="error",
                        stage="cad3d",
                        code="CAD002",
                        file=str(stl_path),
                        message=(
                            f"Enclosure outer footprint ({metrics['size_x_mm']}x{metrics['size_y_mm']}mm) "
                            f"is smaller than required ({min_outer_x:.2f}x{min_outer_y:.2f}mm)."
                        ),
                    )
                )

            dims = enclosure_dimensions(pcb, enclosure)
            expected = shell_volume_mm3(
                dims["outer_w"], dims["outer_d"], dims["outer_h"], dims["wall"]
            )
            err = relative_error(expected, float(metrics["volume_mm3"]))
            metrics["expected_volume_mm3"] = round(expected, 3)
            metrics["volume_error_pct"] = round(err * 100.0, 3)
            if err > 0.02:
                diagnostics.append(
                    Diagnostic(
                        severity="error",
                        stage="cad3d",
                        code="CAD003",
                        file=str(stl_path),
                        message=(
                            f"Enclosure volume {metrics['volume_mm3']:.1f}mm3 differs from the analytic "
                            f"shell volume {expected:.1f}mm3 by {err * 100:.2f}%."
                        ),
                        suggestion="Regenerate the STL; a mismatch means walls or cavity are inconsistent.",
                    )
                )

        passed = not any(d.severity == "error" for d in diagnostics)
        return VerificationResult(
            tool_name="cad3d_verifier",
            stage="cad3d",
            mode="static_preflight",
            passed=passed,
            return_code=0 if passed else 1,
            diagnostics=diagnostics,
            metrics=metrics,
        )


class CadQueryAdapter:
    """Execute a CadQuery Python script if `cadquery` is installed."""

    def run_script(self, script_path: Path) -> VerificationResult:
        script_path = script_path.resolve()
        try:
            import cadquery  # type: ignore  # noqa: F401
        except ImportError:
            return VerificationResult(
                tool_name="cadquery",
                stage="cad3d",
                mode="eda_binary",
                passed=True,
                tool_available=False,
                raw_log="cadquery Python package not installed; skipped STEP export.",
            )
        rc, out = run_tool_command([sys.executable, str(script_path)], cwd=script_path.parent)
        diags: list[Diagnostic] = []
        if rc != 0:
            diags.append(
                Diagnostic(
                    severity="error",
                    stage="cad3d",
                    code="CADQUERY_FAIL",
                    file=str(script_path),
                    message=out.splitlines()[-1] if out.splitlines() else "CadQuery script failed.",
                )
            )
        return VerificationResult(
            tool_name="cadquery",
            stage="cad3d",
            mode="eda_binary",
            passed=(rc == 0),
            tool_available=True,
            return_code=rc,
            diagnostics=diags,
            raw_log=out,
        )
