"""Unified hardware specification schema and cross-domain Co-Design Bus."""

from unichip.spec.co_design import CoDesignIssue, validate_co_design
from unichip.spec.schema import (
    EnclosureSpec,
    HardwareSpec,
    MountingHole,
    PcbComponent,
    PcbNet,
    PcbSpec,
    PortSpec,
    SiliconSpec,
    load_spec,
    spec_from_dict,
)

__all__ = [
    "CoDesignIssue",
    "EnclosureSpec",
    "HardwareSpec",
    "MountingHole",
    "PcbComponent",
    "PcbNet",
    "PcbSpec",
    "PortSpec",
    "SiliconSpec",
    "load_spec",
    "spec_from_dict",
    "validate_co_design",
]
