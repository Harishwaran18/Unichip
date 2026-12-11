"""UniChip — autonomous, physics-verified hardware engineering for VLSI, PCB, and 3D CAD."""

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

__version__ = "0.3.0"

__all__ = [
    "EnclosureSpec",
    "HardwareSpec",
    "MountingHole",
    "PcbComponent",
    "PcbNet",
    "PcbSpec",
    "PortSpec",
    "SiliconSpec",
    "__version__",
    "load_spec",
    "spec_from_dict",
]
