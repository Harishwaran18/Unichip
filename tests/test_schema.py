"""Specification loading, YAML fallback parsing, and validation."""

from __future__ import annotations

import json

import pytest
import yaml

from unichip.spec.schema import (
    HardwareSpec,
    PortSpec,
    SiliconSpec,
    _parse_minimal_yaml,
    _parse_scalar,
    load_spec,
    spec_from_dict,
)


def _examples(examples_dir):
    return sorted(examples_dir.glob("*.yaml"))


def test_fallback_yaml_matches_pyyaml(examples_dir):
    for path in _examples(examples_dir):
        parsed = _parse_minimal_yaml(path.read_text(encoding="utf-8"))
        expected = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert parsed == expected, f"fallback parser diverged for {path.name}"


def test_scalar_parsing_keeps_leading_zero_strings():
    assert _parse_scalar("0603") == "0603"
    assert _parse_scalar("42") == 42
    assert _parse_scalar("3.3") == 3.3
    assert _parse_scalar("true") is True
    assert _parse_scalar("null") is None
    assert _parse_scalar('"quoted"') == "quoted"
    assert _parse_scalar("[1, 2]") == [1, 2]


def test_load_yaml_example(pwm_spec_path):
    spec = load_spec(pwm_spec_path)
    assert spec.name == "pwm_led"
    assert spec.silicon is not None
    assert spec.silicon.module_name == "pwm_led"
    assert spec.silicon.template == "pwm_ctrl"
    assert {p.name for p in spec.silicon.ports} == {"enable", "duty", "pwm_out"}
    assert spec.pcb is not None
    assert len(spec.pcb.mounting_holes) == 4
    assert spec.pcb.pin_map["pwm_out"] == "PWM"
    assert spec.enclosure is not None and spec.enclosure.enabled


def test_load_json_roundtrip(tmp_path, pwm_spec_path):
    spec = load_spec(pwm_spec_path)
    payload = {
        "name": spec.name,
        "version": spec.version,
        "summary": spec.summary,
        "silicon": {
            "module_name": spec.silicon.module_name,
            "clock_mhz": spec.silicon.clock_mhz,
            "target_pdk": spec.silicon.target_pdk,
            "template": spec.silicon.template,
            "ports": [vars(p) for p in spec.silicon.ports],
        },
    }
    json_path = tmp_path / "spec.json"
    json_path.write_text(json.dumps(payload), encoding="utf-8")
    reloaded = load_spec(json_path)
    assert reloaded.name == spec.name
    assert reloaded.silicon.ports[0].name == spec.silicon.ports[0].name


def test_missing_name_is_rejected():
    with pytest.raises(ValueError):
        spec_from_dict({"summary": "no name"})


def test_missing_file_is_reported(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_spec(tmp_path / "nope.yaml")


def test_spec_from_dict_defaults():
    spec = spec_from_dict(
        {
            "name": "minimal",
            "silicon": {
                "module_name": "minimal",
                "ports": [{"name": "q", "direction": "output"}],
            },
        }
    )
    assert isinstance(spec, HardwareSpec)
    assert spec.silicon.clock_mhz == 50.0
    assert spec.silicon.target_pdk == "sky130"
    assert spec.pcb is None and spec.enclosure is None
    assert spec.silicon.ports[0].width == 1


def test_silicon_spec_is_dataclass_default():
    sil = SiliconSpec(module_name="m", ports=[PortSpec("a", "input")])
    assert sil.reset_active_low is True
    assert sil.clock_port == "clk"
