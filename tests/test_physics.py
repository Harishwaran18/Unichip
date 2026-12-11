"""Unit tests for the closed-form physics used by the verifiers."""

from __future__ import annotations

import math

import pytest

from unichip.spec.physics import (
    enclosure_surface_area_mm2,
    ipc2221_width_mm,
    mesh_volume_mm3,
    relative_error,
    shell_volume_mm3,
    thermal_resistance_c_per_w,
    thermal_rise_c,
    trace_resistance_ohm,
)


def test_ipc2221_reference_points():
    # 1 A, 1 oz, 10 C rise on external copper is ~0.30 mm in every IPC table.
    assert ipc2221_width_mm(1.0) == pytest.approx(0.300, abs=0.005)
    assert ipc2221_width_mm(2.0) == pytest.approx(0.781, abs=0.01)
    # Twice the copper halves the width.
    assert ipc2221_width_mm(1.0, copper_oz=2.0) == pytest.approx(0.150, abs=0.005)
    # Allowing a larger rise permits a narrower trace.
    assert ipc2221_width_mm(1.0, temp_rise_c=20.0) < ipc2221_width_mm(1.0)
    # Inner layers run hotter, so they need more copper.
    assert ipc2221_width_mm(1.0, external=False) > ipc2221_width_mm(1.0, external=True)


def test_ipc2221_scales_with_current():
    widths = [ipc2221_width_mm(i / 10.0) for i in range(1, 11)]
    assert widths == sorted(widths)
    assert ipc2221_width_mm(0) == 0.0
    with pytest.raises(ValueError):
        ipc2221_width_mm(1.0, copper_oz=0)


def test_trace_resistance_matches_hand_calculation():
    # 100 mm x 1 mm of 1 oz copper is about 50 mOhm at 25 C.
    assert trace_resistance_ohm(100.0, 1.0) == pytest.approx(0.050, rel=0.02)
    hot = trace_resistance_ohm(100.0, 1.0, temp_c=85.0)
    assert hot > trace_resistance_ohm(100.0, 1.0)


def test_thermal_model():
    area = enclosure_surface_area_mm2(46, 36, 14)
    assert area == pytest.approx(5608.0)
    assert thermal_rise_c(1.0, area) == pytest.approx(35.66, abs=0.05)
    assert thermal_rise_c(0.0, area) == 0.0
    assert thermal_resistance_c_per_w(area) == pytest.approx(35.66, abs=0.05)
    assert thermal_rise_c(2.0, area) == pytest.approx(2 * thermal_rise_c(1.0, area), rel=1e-9)


def test_mesh_volume_of_unit_cube():
    # Unit cube: 8 corners, 12 outward-facing triangles.
    v = [
        (0, 0, 0),
        (1, 0, 0),
        (1, 1, 0),
        (0, 1, 0),
        (0, 0, 1),
        (1, 0, 1),
        (1, 1, 1),
        (0, 1, 1),
    ]
    faces = [
        (0, 2, 1),
        (0, 3, 2),  # bottom (z=0)
        (4, 5, 6),
        (4, 6, 7),  # top (z=1)
        (0, 1, 5),
        (0, 5, 4),  # front (y=0)
        (1, 2, 6),
        (1, 6, 5),  # right (x=1)
        (2, 3, 7),
        (2, 7, 6),  # back (y=1)
        (3, 0, 4),
        (3, 4, 7),  # left (x=0)
    ]
    triangles = [(v[a], v[b], v[c]) for a, b, c in faces]
    assert mesh_volume_mm3(triangles) == pytest.approx(1.0)


def test_shell_volume_is_outer_minus_cavity():
    assert shell_volume_mm3(46, 36, 14, 2) == pytest.approx(46 * 36 * 14 - 42 * 32 * 12)
    assert shell_volume_mm3(46, 36, 14, 2) == pytest.approx(7056.0)
    # Walls thicker than half the footprint leave no cavity: a solid block.
    assert shell_volume_mm3(10, 10, 10, 6) == pytest.approx(1000.0)


def test_relative_error_handles_zero_reference():
    assert relative_error(0, 0) == 0.0
    assert math.isinf(relative_error(0, 1))
    assert relative_error(100, 98) == pytest.approx(0.02)
