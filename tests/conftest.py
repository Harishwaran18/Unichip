"""Shared pytest fixtures and toolchain detection."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


def has_tool(name: str) -> bool:
    return shutil.which(name) is not None


EDA_STACK = all(has_tool(t) for t in ("verilator", "iverilog", "vvp", "yosys"))
requires_eda = pytest.mark.skipif(not EDA_STACK, reason="verilator/iverilog/yosys not installed")


@pytest.fixture
def examples_dir() -> Path:
    return EXAMPLES


@pytest.fixture
def pwm_spec_path() -> Path:
    return EXAMPLES / "pwm_led.yaml"
