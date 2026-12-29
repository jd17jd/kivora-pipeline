"""Tests de los hooks de .claude/hooks/: se ejecutan como los lanza Claude Code."""

import importlib.util
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HOOKS = ROOT / ".claude" / "hooks"

_spec = importlib.util.spec_from_file_location("stop_quality_gate", HOOKS / "stop_quality_gate.py")
stop_gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(stop_gate)


def guard(tool, cwd=ROOT, **tool_input):
    """Código de salida del hook de protección para una llamada a herramienta."""
    event = {"tool_name": tool, "tool_input": tool_input, "cwd": str(cwd)}
    return subprocess.run([sys.executable, str(HOOKS / "guard_protected_dirs.py")],
                          input=json.dumps(event), capture_output=True, text=True,
                          encoding="utf-8").returncode


@pytest.mark.parametrize("tool", ["Edit", "Write"])
@pytest.mark.parametrize("path", [
    "data/inbox/2026-09-01/orders.csv",
    str(ROOT / "data/inbox/2026-09-01/orders.csv"),
    str(ROOT / "sql/../data/inbox/x.csv"),
    str(ROOT / "deliveries/delivery-1/x.csv"),
])
def test_guard_blocks_file_tools(tool, path):
    assert guard(tool, file_path=path) == 2


def test_guard_resolves_relative_path_from_cwd():
    assert guard("Write", cwd=ROOT / "data", file_path="inbox/x.csv") == 2


@pytest.mark.parametrize("command", [
    "rm -rf data/inbox",
    f"echo x > '{ROOT}/data/inbox/x.csv'",
    "sed -i '' 's/a/b/' data/inbox/2026-09-01/orders.csv",
    "cd data/inbox && touch x.csv",
])
def test_guard_blocks_bash_writes(command):
    assert guard("Bash", command=command) == 2


@pytest.mark.parametrize("command", [
    "Set-Content data/inbox/x.csv 'a'",
    "remove-item -Recurse .\\data\\inbox",
    "'a' | Out-File deliveries\\x.csv",
    "'a' > data\\inbox\\x.csv",
])
def test_guard_blocks_powershell_writes(command):
    assert guard("PowerShell", command=command) == 2


@pytest.mark.parametrize("tool, tool_input", [
    ("Edit", {"file_path": str(ROOT / "sql/staging.sql")}),
    ("Write", {"file_path": str(ROOT / "data/inbox_notes.md")}),
    ("Bash", {"command": "head -3 data/inbox/2026-09-01/orders.csv"}),
    ("Bash", {"command": "uv run python -m kivora --inbox data/inbox --out output"}),
    ("PowerShell", {"command": "Get-Content data/inbox/2026-09-01/orders.csv"}),
    ("PowerShell", {"command": "Set-Content output/x.csv 'a'"}),
])
def test_guard_allows_reads_and_other_paths(tool, tool_input):
    assert guard(tool, **tool_input) == 0


def run_stop(monkeypatch, codes, stop_hook_active=False):
    """Código de salida del hook Stop con resultados simulados de test y acceptance."""
    monkeypatch.setattr(stop_gate, "run", lambda task: (codes[task], f"salida de {task}"))
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"stop_hook_active": stop_hook_active})))
    try:
        stop_gate.main()
    except SystemExit as stop:
        return stop.code
    return 0


@pytest.mark.parametrize("task", ["test", "acceptance"])
def test_stop_blocks_when_gate_fails(monkeypatch, capsys, task):
    """Exit 2 y el detalle por stderr, que es lo que Claude Code devuelve al agente."""
    codes = {"test": 0, "acceptance": 0, task: 1}
    assert run_stop(monkeypatch, codes) == 2
    assert f"salida de {task}" in capsys.readouterr().err


def test_stop_does_not_loop(monkeypatch):
    """Si el turno ya venía de un bloqueo, el fallo se muestra (exit 1) sin volver a bloquear."""
    assert run_stop(monkeypatch, {"test": 1, "acceptance": 0}, stop_hook_active=True) == 1


def test_stop_allows_when_green(monkeypatch):
    assert run_stop(monkeypatch, {"test": 0, "acceptance": 0}) == 0
