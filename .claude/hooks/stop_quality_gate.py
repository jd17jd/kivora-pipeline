#!/usr/bin/env python3
"""
Stop hook: quality gate al finalizar la sesión.
Ejecuta `tasks.py test` y `tasks.py acceptance`; avisa si alguno falla.
Si `acceptance` aún no está definido (argparse devuelve 2 con stderr vacío),
degrada con aviso en lugar de romper.
"""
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


def main() -> None:
    print(f"\n{SEP}")
    print("🔍  Quality gate (Stop hook)")
    print(SEP)

    failures = []

    # --- test ---
    print("\n▶  uv run python tasks.py test")
    code, output = run("test")
    print(output.rstrip())
    if code != 0:
        failures.append("test")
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
        print(f"✗  acceptance  FALLÓ (exit {code})")
    else:
        print(output.rstrip())
        print("✓  acceptance  OK")

    # --- resumen ---
    print(f"\n{SEP}")
    if failures:
        print(f"⛔  Quality gate ROJO — fallaron: {', '.join(failures)}")
        print("    No des el trabajo por terminado hasta que la suite esté en verde.")
    else:
        print("✅  Quality gate VERDE — puedes cerrar la sesión.")
    print(SEP + "\n")


if __name__ == "__main__":
    main()
