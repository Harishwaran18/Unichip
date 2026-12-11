"""Closed-form physics used by the verifiers.

Every formula here is a published engineering approximation, not a fitted
constant. Keeping them in one module makes the numbers in a sign-off report
traceable to an equation and easy to unit-test.
"""

from __future__ import annotations

import math

# IPC-2221B curve-fit constants (A = (I / (k * dT^0.44)) ^ (1 / 0.725), A in mil^2).
_IPC_K_EXTERNAL = 0.048
_IPC_K_INTERNAL = 0.024
_MIL_PER_OZ = 1.378  # 1 oz copper = 1.378 mil
_MM_PER_MIL = 0.0254

# Natural-convection film coefficient for a small, closed plastic enclosure (W/m^2K).
DEFAULT_CONVECTION_W_M2K = 5.0


def ipc2221_width_mm(
    current_a: float,
    copper_oz: float = 1.0,
    temp_rise_c: float = 10.0,
    external: bool = True,
) -> float:
    """Minimum conductor width for a current, per IPC-2221B.

    ``current_a`` in amps, ``copper_oz`` in ounces per square foot,
    ``temp_rise_c`` the allowed conductor temperature rise. Returns millimetres.
    """
    if current_a <= 0:
        return 0.0
    if copper_oz <= 0 or temp_rise_c <= 0:
        raise ValueError("copper_oz and temp_rise_c must be positive")
    k = _IPC_K_EXTERNAL if external else _IPC_K_INTERNAL
    area_mil2 = (current_a / (k * temp_rise_c**0.44)) ** (1.0 / 0.725)
    thickness_mil = copper_oz * _MIL_PER_OZ
    return area_mil2 / thickness_mil * _MM_PER_MIL


def trace_resistance_ohm(
    length_mm: float,
    width_mm: float,
    copper_oz: float = 1.0,
    temp_c: float = 25.0,
) -> float:
    """DC resistance of a rectangular copper trace."""
    if width_mm <= 0 or copper_oz <= 0:
        raise ValueError("width_mm and copper_oz must be positive")
    rho_20 = 1.72e-8  # ohm-metre
    alpha = 0.00393  # per degree C
    thickness_m = copper_oz * _MIL_PER_OZ * _MM_PER_MIL / 1000.0
    area_m2 = (width_mm / 1000.0) * thickness_m
    return rho_20 * (1 + alpha * (temp_c - 20.0)) * (length_mm / 1000.0) / area_m2


def enclosure_surface_area_mm2(width_mm: float, depth_mm: float, height_mm: float) -> float:
    """Total external surface area of a rectangular enclosure."""
    return 2.0 * (width_mm * depth_mm + width_mm * height_mm + depth_mm * height_mm)


def thermal_rise_c(
    power_w: float,
    surface_area_mm2: float,
    convection_w_m2k: float = DEFAULT_CONVECTION_W_M2K,
) -> float:
    """Steady-state temperature rise of a sealed enclosure in still air.

    ``dT = P / (h * A)`` with ``h`` the combined convection/radiation film
    coefficient. This is the lumped-capacitance model used for first-order
    electronics thermal budgets; it ignores internal air stratification.
    """
    if power_w <= 0:
        return 0.0
    if surface_area_mm2 <= 0:
        raise ValueError("surface_area_mm2 must be positive")
    return power_w / (convection_w_m2k * surface_area_mm2 / 1e6)


def thermal_resistance_c_per_w(
    surface_area_mm2: float,
    convection_w_m2k: float = DEFAULT_CONVECTION_W_M2K,
) -> float:
    """Enclosure-to-ambient thermal resistance in degrees C per watt."""
    if surface_area_mm2 <= 0:
        raise ValueError("surface_area_mm2 must be positive")
    return 1.0 / (convection_w_m2k * surface_area_mm2 / 1e6)


def mesh_volume_mm3(
    triangles: list[
        tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]
    ],
) -> float:
    """Signed volume of a closed triangle mesh via the divergence theorem.

    ``V = sum(dot(a, cross(b, c)) / 6)``. The sign depends on winding; callers
    that only care about magnitude should take ``abs``.
    """
    total = 0.0
    for a, b, c in triangles:
        total += (
            a[0] * (b[1] * c[2] - b[2] * c[1])
            - a[1] * (b[0] * c[2] - b[2] * c[0])
            + a[2] * (b[0] * c[1] - b[1] * c[0])
        )
    return total / 6.0


def shell_volume_mm3(width: float, depth: float, height: float, wall: float) -> float:
    """Analytic volume of an open-top cup: outer box minus the inner cavity."""
    if min(width, depth, height, wall) <= 0:
        return 0.0
    inner = max(width - 2 * wall, 0.0) * max(depth - 2 * wall, 0.0) * max(height - wall, 0.0)
    return width * depth * height - inner


def relative_error(reference: float, measured: float) -> float:
    """Absolute relative error, 0 when both are zero."""
    if reference == 0:
        return 0.0 if measured == 0 else math.inf
    return abs(measured - reference) / abs(reference)
