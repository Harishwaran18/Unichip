"""Deterministic verification adapters for VLSI, PCB, SPICE, and 3D CAD."""

from unichip.adapters.base import Diagnostic, VerificationResult, find_tool, run_tool_command
from unichip.adapters.cad3d import Cad3DVerifier, CadQueryAdapter, verify_stl_watertight
from unichip.adapters.ngspice import NgspiceAdapter, SpiceStaticChecker
from unichip.adapters.pcb import KiCadCliAdapter, PcbNetlistVerifier
from unichip.adapters.vlsi import (
    IcarusVerilogAdapter,
    OpenSTAAdapter,
    RtlStaticAnalyzer,
    VerilatorAdapter,
    YosysAdapter,
)

__all__ = [
    "Cad3DVerifier",
    "CadQueryAdapter",
    "Diagnostic",
    "IcarusVerilogAdapter",
    "KiCadCliAdapter",
    "NgspiceAdapter",
    "OpenSTAAdapter",
    "PcbNetlistVerifier",
    "RtlStaticAnalyzer",
    "SpiceStaticChecker",
    "VerificationResult",
    "VerilatorAdapter",
    "YosysAdapter",
    "find_tool",
    "run_tool_command",
    "verify_stl_watertight",
]
