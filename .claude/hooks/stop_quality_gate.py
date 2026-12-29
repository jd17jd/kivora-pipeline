#!/usr/bin/env python3
"""
Stop hook: quality gate al finalizar la sesión.
Ejecuta `tasks.py test` y `tasks.py acceptance`. Si alguno falla, escribe el detalle en
stderr y sale con código 2: Claude Code no deja terminar el turno y devuelve el fallo
al agente. Si el turno ya venía de un bloqueo (`stop_hook_active`) y sigue en rojo, sale
con 1: el usuario ve el error, pero no se entra en un bucle infinito.
Si `acceptance` aún no está definido (argparse devuelve 2 con stderr vacío),
degrada con aviso en lugar de romper.
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent  # repo root
UV = ["uv", "run", "python", "tasks.py"]

SEP = "─" * 60


def run(task: str) -> tuple[int, str]:
    result = subprocess.run(
        UV + [task],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    return result.returncode, result.stdout + result.stderr


def already_blocked() -> bool:
    """True si este Stop es la continuación de un bloqueo anterior del hook."""
    try:
        return bool(json.load(sys.stdin).get("stop_hook_active"))
    except (ValueError, AttributeError):
        return False


def main() -> None:
    retry = already_blocked()
    print(f"\n{SEP}")
    print("🔍  Quality gate (Stop hook)")
    print(SEP)

    failures = []
    details = []

    # --- test ---
    print("\n▶  uv run python tasks.py test")
    code, output = run("test")
    print(output.rstrip())
    if code != 0:
        failures.append("test")
        details.append(output.rstrip())
        print(f"✗  test  FALLÓ (exit {code})")
    else:
        print("✓  test  OK")

    # --- acceptance ---
    print("\n▶  uv run python tasks.py acceptance")
    code, output = run("acceptance")

    # argparse imprime "invalid choice" en stderr y sale con 2
    # cuando el subcomando no existe todavía
    if code == 2 and (
        "invalid choice" in output or "argument task" in output or output.strip() == ""
    ):
        print("⚠  acceptance aún no está definido — se omite (fase 4 pendiente).")
    elif code != 0:
        print(output.rstrip())
        failures.append("acceptance")
        details.append(output.rstrip())
        print(f"✗  acceptance  FALLÓ (exit {code})")
    else:
        print(output.rstrip())
        print("✓  acceptance  OK")

    # --- resumen ---
    print(f"\n{SEP}")
    if failures:
        print(f"⛔  Quality gate ROJO — fallaron: {', '.join(failures)}")
    else:
        print("✅  Quality gate VERDE — puedes cerrar la sesión.")
    print(SEP + "\n")

    if failures:
        print("\n\n".join(details), file=sys.stderr)
        print(
            f"Quality gate ROJO: fallaron {', '.join(failures)}. "
            "No des el trabajo por terminado hasta que la suite esté en verde.",
            file=sys.stderr,
        )
        sys.exit(1 if retry else 2)


if __name__ == "__main__":
    main()
