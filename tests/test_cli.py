"""CLI behaviour tests."""

from __future__ import annotations

import json
import shutil

import pytest

from unichip.cli import main


def test_validate_clean_spec(pwm_spec_path, capsys):
    assert main(["validate", str(pwm_spec_path)]) == 0
    assert "clean" in capsys.readouterr().out


def test_validate_reports_errors(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text(
        "name: bad\n"
        "silicon:\n"
        "  module_name: bad\n"
        "  clock_mhz: -1\n"
        "  ports:\n"
        "    - name: a\n"
        "      direction: input\n"
        "    - name: a\n"
        "      direction: input\n",
        encoding="utf-8",
    )
    assert main(["validate", str(bad)]) == 1


def test_validate_json_output(pwm_spec_path, capsys):
    assert main(["validate", str(pwm_spec_path), "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == []


def test_doctor_lists_toolchain(capsys):
    assert main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "verilator" in out and "kicad-cli" in out


def test_init_scaffolds_runnable_project(tmp_path, capsys):
    project = tmp_path / "new_chip"
    assert main(["init", str(project)]) == 0
    spec = project / "hardware.yaml"
    assert spec.exists()
    assert main(["validate", str(spec)]) == 0
    assert main(["run", str(spec), "-o", str(tmp_path / "build")]) == 0
    assert (tmp_path / "build" / "REPORT.md").exists()


def test_init_refuses_to_overwrite(tmp_path):
    assert main(["init", str(tmp_path)]) == 0
    assert main(["init", str(tmp_path)]) == 2
    assert main(["init", str(tmp_path), "--force"]) == 0


def test_run_json_report(tmp_path, pwm_spec_path, capsys):
    code = main(["run", str(pwm_spec_path), "-o", str(tmp_path), "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert payload["passed"] is True
    assert payload["project_name"] == "pwm_led"


def test_run_missing_spec_returns_error_code(tmp_path, capsys):
    assert main(["run", str(tmp_path / "ghost.yaml")]) == 2
    assert "not found" in capsys.readouterr().err


def test_export_without_kicad(tmp_path, capsys):
    if shutil.which("kicad-cli"):
        pytest.skip("kicad-cli is installed; the missing-tool path cannot be exercised")
    pcb = tmp_path / "board.kicad_pcb"
    pcb.write_text("(kicad_pcb)", encoding="utf-8")
    assert main(["export", str(pcb), "-o", str(tmp_path / "fab")]) == 2
    assert "kicad-cli" in capsys.readouterr().err


def test_version_flag(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert "unichip" in capsys.readouterr().out


def test_run_strict_flag_fails_on_warnings(tmp_path):
    spec = tmp_path / "warn.yaml"
    spec.write_text(
        "name: warn_only\n"
        "pcb:\n"
        "  board_width_mm: 40\n"
        "  board_height_mm: 30\n"
        "  components:\n"
        "    - ref: U1\n"
        "      value: IC\n"
        "      footprint: QFN\n"
        "      x_mm: 20\n"
        "      y_mm: 15\n"
        "      width_mm: 4\n"
        "      height_mm: 4\n"
        "      is_ic: true\n"
        "      has_decoupling: false\n"
        "  nets:\n"
        "    - name: N1\n"
        "      nodes: [U1.1, U1.2]\n"
        "      trace_width_mm: 0.25\n",
        encoding="utf-8",
    )
    assert main(["run", str(spec), "-o", str(tmp_path / "a")]) == 0
    assert main(["run", str(spec), "-o", str(tmp_path / "b"), "--strict"]) == 1
