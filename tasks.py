"""Task runner. Works the same on Windows, macOS and Linux.

    python tasks.py              list the tasks
    python tasks.py run          run the pipeline over data/inbox
"""

import argparse
import csv
import filecmp
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PYTHON = sys.executable
DELIVERIES = {1: "KIV-101", 2: "KIV-102"}


def _module(*args):
    env = {**os.environ, "PYTHONUTF8": "1"}  # correct accents on Windows too
    return subprocess.call([PYTHON, "-m", *args], cwd=ROOT, env=env)


def setup(_):
    """Check the environment."""
    if sys.version_info < (3, 11):
        print("Hace falta Python 3.11 o superior.")
        return 1
    missing = []
    for module in ("pytest", "tzdata"):
        try:
            __import__(module)
        except ImportError:
            missing.append(module)
    if missing:
        print(f"Faltan dependencias: {', '.join(missing)}. Ejecuta: uv sync")
        return 1
    print(f"Python {sys.version.split()[0]} OK. Dependencias OK.")
    return 0


def run(_):
    """Run the pipeline: data/inbox -> output/."""
    return _module("kivora")


def test(_):
    """Run the tests."""
    return _module("pytest", "-q")


def check(_):
    """Basic checks on output/."""
    return _module("kivora.check")


def reset(_):
    """Delete output/."""
    target = ROOT / "output"
    if target.exists():
        shutil.rmtree(target)
        print("Borrado output/")
    else:
        print("Nada que borrar.")
    return 0


def deliver(args):
    """Simulate the shop: drop delivery N in data/inbox/ and its ticket in docs/tickets/."""
    n = args.n
    if n not in DELIVERIES:
        print(f"No hay entrega {n}: son la 1 y la 2.")
        return 1
    if n == 2 and not (ROOT / "docs" / "tickets" / f"{DELIVERIES[1]}.md").exists():
        print("Antes de la entrega 2 hay que recibir la 1: python tasks.py deliver 1")
        return 1
    source = ROOT / "deliveries" / f"delivery-{n}"
    inbox = ROOT / "data" / "inbox"
    ticket = DELIVERIES[n]
    if not (source / f"{ticket}.md").exists():
        print(f"Falta {source.relative_to(ROOT)}/{ticket}.md: la entrega está incompleta.")
        return 1
    days = sorted(p for p in source.iterdir() if p.is_dir())
    for day in days:
        target = inbox / day.name
        if target.exists():
            print(f"{target.relative_to(ROOT)} ya existe: la entrega {n} ya se había recibido.")
            return 1
    for day in days:
        shutil.copytree(day, inbox / day.name)
    shutil.copy(source / f"{ticket}.md", ROOT / "docs" / "tickets" / f"{ticket}.md")
    print(f"Entregados {len(days)} días en data/inbox/ ({days[0].name} .. {days[-1].name})")
    print(f"Nuevo ticket: docs/tickets/{ticket}.md")
    return 0


def acceptance(_):
    """Run the pipeline on data/inbox/ and verify spec scenarios. Exit 0 only if all pass."""
    inbox = ROOT / "data" / "inbox"
    reference = ROOT / "data" / "reference"
    failures = []

    def fail(scenario, msg):
        failures.append(f"  FAIL [{scenario}]: {msg}")

    def read_csv(path):
        with open(path, encoding="utf-8", newline="") as fh:
            return list(csv.DictReader(fh))

    # --- Run pipeline into a temp dir ---
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        env = {**os.environ, "PYTHONUTF8": "1"}
        rc = subprocess.call(
            [PYTHON, "-m", "kivora", "--inbox", str(inbox), "--reference", str(reference), "--out", str(out)],
            cwd=ROOT, env=env,
        )
        if rc != 0:
            print("FAIL: pipeline exited with code", rc)
            return 1

        # Scenario: required files exist
        for fname in ("daily_customer_metrics.csv", "rejected.csv", "quality_report.json"):
            if not (out / fname).exists():
                fail("output files", f"{fname} not found in output")

        if failures:
            for f in failures:
                print(f)
            return 1

        metrics = read_csv(out / "daily_customer_metrics.csv")
        rejected = read_csv(out / "rejected.csv")

        # Scenario: fila de métricas para C011 el 2026-09-04
        c011_04 = [r for r in metrics if r["metric_date"] == "2026-09-04" and r["customer_id"] == "C011"]
        if not c011_04:
            fail("C011 2026-09-04", "row not found in daily_customer_metrics.csv")
        else:
            r = c011_04[0]
            checks = {
                "country": ("ES", r.get("country")),
                "orders_count": ("1", r.get("orders_count")),
                "gross_amount": ("49.04", r.get("gross_amount")),
                "refunded_amount": ("20.00", r.get("refunded_amount")),
                "net_amount": ("29.04", r.get("net_amount")),
                "refunds_count": ("1", r.get("refunds_count")),
            }
            for col, (expected, actual) in checks.items():
                if actual != expected:
                    fail("C011 2026-09-04", f"{col}: expected {expected!r}, got {actual!r}")

        # Scenario: múltiples devoluciones sobre el mismo pedido (K-10068)
        c011_06 = [r for r in metrics if r["metric_date"] == "2026-09-06" and r["customer_id"] == "C011"]
        if not c011_06:
            fail("C011 2026-09-06", "row not found in daily_customer_metrics.csv")
        else:
            for col, expected in (("refunded_amount", "15.50"), ("refunds_count", "1")):
                actual = c011_06[0].get(col)
                if actual != expected:
                    fail("C011 2026-09-06", f"{col}: expected {expected!r}, got {actual!r}")

        # Scenarios: registros rechazados, cada uno con su motivo exacto
        reasons = {(r.get("source"), r.get("record_id"), r.get("reason")) for r in rejected}
        for row in (
            ("refunds", "R-1003", "order not found: K-19999"),
            ("refunds", "R-1005", "order not confirmed: K-10149 (status=cancelled)"),
            ("refunds", "R-1006", "duplicate record"),
            ("refunds", "R-1009", "refund exceeds order: K-10148"),
            ("refunds", "R-1035", "refund exceeds order: K-10155"),
            ("orders", "K-10062", "no captured payment"),
            ("orders", "K-10149", "order cancelled"),
            ("orders", "K-10060", "duplicate record"),
            ("orders", "K-10151", "superseded by newer version"),
        ):
            if row not in reasons:
                fail("rejected.csv", f"missing row {','.join(row)}")

        # Scenario: el bruto y los pedidos coinciden con daily_sales
        sales = read_csv(out / "daily_sales.csv")
        for col in ("orders_count", "gross_amount"):
            in_metrics = sum(float(r[col]) for r in metrics)
            in_sales = sum(float(r[col]) for r in sales)
            if abs(in_metrics - in_sales) > 0.005:
                fail("coherencia con daily_sales", f"{col}: metrics {in_metrics:.2f}, daily_sales {in_sales:.2f}")

        # Scenario: R-1006 deduplicado — solo un cómputo para C028 el 2026-09-05
        c028_05 = [r for r in metrics if r["metric_date"] == "2026-09-05" and r["customer_id"] == "C028"]
        if c028_05:
            actual = c028_05[0].get("refunded_amount", "")
            try:
                if abs(float(actual) - 12.00) > 0.01:
                    fail("R-1006 dedup", f"refunded_amount for C028 2026-09-05: expected 12.00, got {actual!r}")
            except ValueError:
                fail("R-1006 dedup", f"refunded_amount not numeric: {actual!r}")

        # Scenario: quality_report.json — los 3 checks pasan (el exceso ya está en rejected.csv)
        with open(out / "quality_report.json", encoding="utf-8") as fh:
            report = json.load(fh)
        checks_list = report.get("checks", [])
        if len(checks_list) != 3:
            fail("quality_report", f"expected 3 checks, got {len(checks_list)}")
        expected = {
            "net_equals_gross_minus_refunded": (True, 0),
            "refunded_not_exceeds_gross": (True, 0),
            "refunded_not_exceeds_order": (True, 0),
        }
        for chk in checks_list:
            name = chk.get("name")
            if name not in expected:
                fail("quality_report", f"unexpected check name: {name!r}")
                continue
            exp_passed, exp_failed = expected[name]
            if chk.get("passed") != exp_passed:
                fail("quality_report", f"check {name!r}: expected passed={exp_passed}, got {chk.get('passed')}")
            if chk.get("failed_records", 0) != exp_failed:
                fail("quality_report", f"check {name!r}: expected failed_records={exp_failed}, got {chk.get('failed_records', 0)}")

        # Scenario: idempotencia — segunda ejecución produce bytes idénticos
        with tempfile.TemporaryDirectory() as tmp2:
            out2 = Path(tmp2)
            subprocess.call(
                [PYTHON, "-m", "kivora", "--inbox", str(inbox), "--reference", str(reference), "--out", str(out2)],
                cwd=ROOT, env=env,
            )
            for fname in ("daily_customer_metrics.csv", "rejected.csv", "quality_report.json"):
                f1, f2 = out / fname, out2 / fname
                if f1.exists() and f2.exists() and not filecmp.cmp(f1, f2, shallow=False):
                    fail("idempotencia", f"{fname} differs between run 1 and run 2")

    if failures:
        print(f"acceptance: {len(failures)} scenario(s) FAILED")
        for f in failures:
            print(f)
        return 1

    print(f"acceptance: all scenarios passed")
    return 0


TASKS = {
    "setup": setup,
    "run": run,
    "test": test,
    "check": check,
    "reset": reset,
    "deliver": deliver,
    "acceptance": acceptance,
}


def main():
    parser = argparse.ArgumentParser(description="Tareas del proyecto.")
    sub = parser.add_subparsers(dest="task")
    for name, function in TASKS.items():
        command = sub.add_parser(name, help=function.__doc__)
        command.set_defaults(function=function)
        if name == "deliver":
            command.add_argument("n", type=int, help="número de entrega (1 o 2)")
    args = parser.parse_args()
    if args.task is None:
        parser.print_help()
        return 0
    os.chdir(ROOT)
    sys.stdout.reconfigure(encoding="utf-8")
    return args.function(args)


if __name__ == "__main__":
    sys.exit(main())
