"""Run the whole pipeline: raw load, SQL transformations and CSV export."""

import csv
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from kivora import ingest

ROOT = Path(__file__).resolve().parent.parent
SQL_DIR = ROOT / "sql"

_MADRID = ZoneInfo("Europe/Madrid")


def _madrid_date(timestamp):
    """Día natural (AAAA-MM-DD) en Europe/Madrid a partir de un instante UTC ISO-8601.

    El contrato de `daily_sales` fija la fecha en hora peninsular, no en UTC
    (`docs/data-contracts/daily_sales.md`). `zoneinfo` resuelve el horario de
    verano, así que un pedido de las 23:30 UTC en septiembre cae en el día
    siguiente.
    """
    if timestamp is None:
        return None
    moment = datetime.fromisoformat(timestamp)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(_MADRID).date().isoformat()

SCRIPTS = [
    "staging.sql",
    "daily_sales.sql",
    "top_customers.sql",
    "staging_refunds.sql",
    "daily_customer_metrics.sql",
    "rejected.sql",
]
EXPORTS = ["daily_sales", "top_customers", "daily_customer_metrics", "rejected"]


def export_table(conn, table, path):
    cursor = conn.execute(f"SELECT * FROM {table}")
    header = [column[0] for column in cursor.description]
    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(cursor.fetchall())


def _write_quality_report(conn, out):
    checks = []
    rows = conn.execute(
        "SELECT customer_id, SUM(gross_amount), SUM(refunded_amount), SUM(net_amount) "
        "FROM daily_customer_metrics GROUP BY customer_id"
    ).fetchall()

    # Check 1: net_amount == gross_amount - refunded_amount (per row)
    bad_net = conn.execute(
        "SELECT COUNT(*) FROM daily_customer_metrics "
        "WHERE ABS(net_amount - (gross_amount - refunded_amount)) > 0.005"
    ).fetchone()[0]
    checks.append({"name": "net_equals_gross_minus_refunded", "passed": bad_net == 0, "failed_records": bad_net})

    # Check 2: per customer total refunded <= total gross
    bad_refund = sum(1 for _, gross, refunded, _ in rows if refunded > gross + 0.005)
    checks.append({"name": "refunded_not_exceeds_gross", "passed": bad_refund == 0, "failed_records": bad_refund})

    # Check 3: per order total refunded EUR <= order amount EUR (D10)
    bad_order = conn.execute(
        "SELECT COUNT(*) FROM ("
        "  SELECT r.order_id"
        "  FROM stg_refunds r"
        "  JOIN stg_orders o ON o.order_id = r.order_id"
        "  JOIN ref_fx_rates fx ON fx.currency = o.currency"
        "  GROUP BY r.order_id"
        "  HAVING SUM(r.amount_eur) > ROUND(o.total_amount * CAST(fx.rate_to_eur AS REAL), 2) + 0.005"
        ")"
    ).fetchone()[0]
    checks.append({"name": "refunded_not_exceeds_order", "passed": bad_order == 0, "failed_records": bad_order})

    with open(out / "quality_report.json", "w", encoding="utf-8") as fh:
        json.dump({"checks": checks}, fh, indent=2)


def run(inbox, reference, out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    database = out / "warehouse.db"
    if database.exists():
        database.unlink()
    conn = sqlite3.connect(database)
    conn.create_function("madrid_date", 1, _madrid_date, deterministic=True)
    try:
        days = ingest.load_inbox(conn, inbox)
        ingest.load_refunds(conn, inbox)
        ingest.load_reference(conn, reference)
        for script in SCRIPTS:
            conn.executescript((SQL_DIR / script).read_text(encoding="utf-8"))
        for table in EXPORTS:
            export_table(conn, table, out / f"{table}.csv")
        _write_quality_report(conn, out)
        orders = conn.execute("SELECT COUNT(*) FROM stg_orders").fetchone()[0]
    finally:
        conn.close()
    print(f"Días procesados: {len(days)} ({days[0]} .. {days[-1]})" if days else "Sin días.")
    print(f"Pedidos en staging: {orders}")
    print(f"Salida en {out}/: " + ", ".join(f"{t}.csv" for t in EXPORTS) + ", quality_report.json")
