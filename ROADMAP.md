# Roadmap

Priorities are ordered by how much they increase the fraction of a real design
that can be signed off automatically.

## Now — verification depth

- [x] IPC-2221 trace sizing from current
- [x] Enclosure thermal budget
- [x] Analytic STL volume check
- [x] Multi-driver, latch-risk, and undriven-output RTL checks
- [ ] Latch inference detection with full branch analysis
- [ ] Clock-domain crossing detection
- [ ] `always_ff` reset-style consistency checks
- [ ] PCB creepage/clearance from net voltage (IPC-2221 table)
- [ ] Differential-pair and length-matching checks

## Next — open PDK physical design

- [ ] OpenLane 2 / OpenROAD adapter for RTL-to-GDSII on SKY130 and GF180MCU
- [ ] KLayout DRC/LVS wrapper with parsed violation counts
- [ ] Liberty-driven area and power from Yosys `stat -liberty`
- [ ] SDF back-annotation and gate-level simulation
- [ ] Magic layout extraction

## Next — PCB and mechanical

- [ ] KiCad schematic generation, not only layout
- [ ] Autorouting via Freerouting with a routed-board DRC
- [ ] STEP assembly export with PCB, components, and fasteners
- [ ] Thermal FEA hook (e.g. CalculiX) for high-power designs
- [ ] Gerber and drill verification with `gerbv`/`pcb-tools`

## Later — product surface

- [ ] `unichip bench` with VerilogEval/RTLLM-style tasks
- [ ] Web studio for visual co-design
- [ ] Plugin API so third-party adapters ship as separate packages
- [ ] Multi-board systems and cable/harness co-design

## How to claim an item

Open an issue using the feature form, say which box you want, and describe the
tool and the published rule you will verify against. One adapter or check per
pull request keeps review fast.
