"""Tests of the daily sales pipeline."""

import csv
import json
import re
import sqlite3
from pathlib import Path

import pytest

from kivora.pipeline import _write_quality_report, run

ROOT = Path(__file__).resolve().parent.parent
INBOX = ROOT / "data" / "inbox"
REFERENCE = ROOT / "data" / "reference"
INITIAL_DAYS = ["2026-09-01", "2026-09-02", "2026-09-03"]


def read_csv(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def initial_inbox(tmp_path):
    """Copia de los tres primeros días, para que los tests no dependan de entregas posteriores."""
    inbox = tmp_path / "inbox"
    for day in INITIAL_DAYS:
        target = inbox / day
        target.mkdir(parents=True)
        for source in (INBOX / day).iterdir():
            (target / source.name).write_bytes(source.read_bytes())
    return inbox


def write_day(inbox, day, orders, payments, customers):
    folder = inbox / day
    folder.mkdir(parents=True)
    for name, rows in (("orders", orders), ("payments", payments), ("customers", customers)):
        with open(folder / f"{name}.csv", "w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


# Integración (inbox real)
def test_pipeline_generates_daily_sales(tmp_path):
    run(initial_inbox(tmp_path), REFERENCE, tmp_path / "out")
    rows = read_csv(tmp_path / "out" / "daily_sales.csv")
    assert len(rows) > 0


# Integración (inbox real)
def test_sales_dates_are_iso(tmp_path):
    run(initial_inbox(tmp_path), REFERENCE, tmp_path / "out")
    for row in read_csv(tmp_path / "out" / "daily_sales.csv"):
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", row["sales_date"])


# Unitario (fixture)
def test_exact_duplicate_orders_counted_once(tmp_path):
    order = {"order_id": "K-1", "customer_id": "C1", "created_at": "2026-09-01T10:00:00Z",
             "updated_at": "2026-09-01T10:00:00Z", "status": "confirmed",
             "currency": "EUR", "total_amount": "10.00"}
    payment = {"payment_id": "P-1", "order_id": "K-1", "paid_at": "2026-09-01T10:01:00Z",
               "method": "card", "status": "captured", "amount": "10.00"}
    customer = {"customer_id": "C1", "name": "Ana", "country": "ES", "signup_date": "2025-01-01"}
    write_day(tmp_path / "inbox", "2026-09-01", [order, order], [payment], [customer])
    run(tmp_path / "inbox", REFERENCE, tmp_path / "out")
    rows = read_csv(tmp_path / "out" / "daily_sales.csv")
    assert rows[0]["orders_count"] == "1"


# Integración (inbox real)
def test_gross_matches_source_total(tmp_path):
    """El total de daily_sales es la suma de las ventas pagadas convertidas a EUR.

    Aplica rate_to_eur por la moneda del pedido y excluye los rechazados (moneda
    no convertible o importe nulo), como exige docs/data-contracts/daily_sales.md.
    """
    inbox = initial_inbox(tmp_path)
    run(inbox, REFERENCE, tmp_path / "out")
    rates = {r["currency"]: float(r["rate_to_eur"]) for r in read_csv(REFERENCE / "fx_rates.csv")}
    paid = {p["order_id"] for day in INITIAL_DAYS
            for p in read_csv(inbox / day / "payments.csv") if p["status"] == "captured"}
    # Última versión de cada pedido por updated_at, como hace stg_orders.
    latest = {}
    for day in INITIAL_DAYS:
        for o in read_csv(inbox / day / "orders.csv"):
            prev = latest.get(o["order_id"])
            if prev is None or o["updated_at"] >= prev["updated_at"]:
                latest[o["order_id"]] = o
    expected = 0.0
    for o in latest.values():
        if o["order_id"] not in paid or o["status"] == "cancelled":
            continue
        if o["currency"] not in rates or not o["total_amount"]:
            continue  # rechazado: no se usa
        expected += round(float(o["total_amount"]) * rates[o["currency"]], 2)
    total = sum(float(r["gross_amount"]) for r in read_csv(tmp_path / "out" / "daily_sales.csv"))
    assert total == pytest.approx(expected, abs=0.005)


# Unitario (fixture)
def test_daily_sales_converts_to_eur(tmp_path):
    """gross_amount en EUR: un pedido en GBP se multiplica por rate_to_eur (1.17)."""
    order = {"order_id": "K-FX1", "customer_id": "C1", "created_at": "2026-09-01T10:00:00Z",
             "updated_at": "2026-09-01T10:00:00Z", "status": "confirmed",
             "currency": "GBP", "total_amount": "100.00"}
    payment = {"payment_id": "P-FX1", "order_id": "K-FX1", "paid_at": "2026-09-01T10:01:00Z",
               "method": "card", "status": "captured", "amount": "100.00"}
    customer = {"customer_id": "C1", "name": "Ana", "country": "GB", "signup_date": "2025-01-01"}
    write_day(tmp_path / "inbox", "2026-09-01", [order], [payment], [customer])
    run(tmp_path / "inbox", REFERENCE, tmp_path / "out")
    rows = read_csv(tmp_path / "out" / "daily_sales.csv")
    assert len(rows) == 1
    # GBP 100.00 × 1.17 = 117.00
    assert float(rows[0]["gross_amount"]) == pytest.approx(117.00, abs=0.005)


# Unitario (fixture)
def test_top_customers_in_eur(tmp_path):
    """top_customers expresa gross_amount en EUR (GBP 200.00 × 1.17 = 234.00)."""
    order = {"order_id": "K-TC1", "customer_id": "C1", "created_at": "2026-09-01T10:00:00Z",
             "updated_at": "2026-09-01T10:00:00Z", "status": "confirmed",
             "currency": "GBP", "total_amount": "200.00"}
    payment = {"payment_id": "P-TC1", "order_id": "K-TC1", "paid_at": "2026-09-01T10:01:00Z",
               "method": "card", "status": "captured", "amount": "200.00"}
    customer = {"customer_id": "C1", "name": "Ana", "country": "GB", "signup_date": "2025-01-01"}
    write_day(tmp_path / "inbox", "2026-09-01", [order], [payment], [customer])
    run(tmp_path / "inbox", REFERENCE, tmp_path / "out")
    rows = read_csv(tmp_path / "out" / "top_customers.csv")
    assert len(rows) == 1
    assert float(rows[0]["gross_amount"]) == pytest.approx(234.00, abs=0.005)


# Unitario (fixture)
def test_sales_date_uses_madrid_timezone(tmp_path):
    """Un pedido a las 23:30 UTC del 09-01 cae el 09-02 en Europe/Madrid (verano, UTC+2)."""
    order = {"order_id": "K-TZ1", "customer_id": "C1", "created_at": "2026-09-01T23:30:00Z",
             "updated_at": "2026-09-01T23:30:00Z", "status": "confirmed",
             "currency": "EUR", "total_amount": "10.00"}
    payment = {"payment_id": "P-TZ1", "order_id": "K-TZ1", "paid_at": "2026-09-01T23:31:00Z",
               "method": "card", "status": "captured", "amount": "10.00"}
    customer = {"customer_id": "C1", "name": "Ana", "country": "ES", "signup_date": "2025-01-01"}
    write_day(tmp_path / "inbox", "2026-09-01", [order], [payment], [customer])
    run(tmp_path / "inbox", REFERENCE, tmp_path / "out")
    rows = read_csv(tmp_path / "out" / "daily_sales.csv")
    assert len(rows) == 1
    assert rows[0]["sales_date"] == "2026-09-02"


# Unitario (fixture)
def test_daily_sales_unknown_country(tmp_path):
    """País no informado → UNKNOWN: tanto si el cliente no está en customers.csv (C999)
    como si está con el país vacío (C1). Ninguna de las dos ventas se descarta."""
    orders = [
        {"order_id": "K-UC1", "customer_id": "C999", "created_at": "2026-09-01T10:00:00Z",
         "updated_at": "2026-09-01T10:00:00Z", "status": "confirmed",
         "currency": "EUR", "total_amount": "40.00"},
        {"order_id": "K-UC2", "customer_id": "C1", "created_at": "2026-09-01T10:00:00Z",
         "updated_at": "2026-09-01T10:00:00Z", "status": "confirmed",
         "currency": "EUR", "total_amount": "60.00"},
    ]
    payments = [
        {"payment_id": "P-UC1", "order_id": "K-UC1", "paid_at": "2026-09-01T10:01:00Z",
         "method": "card", "status": "captured", "amount": "40.00"},
        {"payment_id": "P-UC2", "order_id": "K-UC2", "paid_at": "2026-09-01T10:01:00Z",
         "method": "card", "status": "captured", "amount": "60.00"},
    ]
    customer = {"customer_id": "C1", "name": "Ana", "country": "", "signup_date": "2025-01-01"}
    write_day(tmp_path / "inbox", "2026-09-01", orders, payments, [customer])
    run(tmp_path / "inbox", REFERENCE, tmp_path / "out")
    rows = read_csv(tmp_path / "out" / "daily_sales.csv")
    assert len(rows) == 1
    assert rows[0]["country"] == "UNKNOWN"
    # Las dos ventas (C999 ausente + C1 con país vacío) suman bajo UNKNOWN: 40 + 60 = 100.
    assert rows[0]["orders_count"] == "2"
    assert float(rows[0]["gross_amount"]) == pytest.approx(100.00, abs=0.005)


# Unitario (fixture)
def test_daily_sales_excludes_unknown_currency(tmp_path):
    """Un pedido en una moneda fuera de fx_rates no suma en daily_sales y va a rejected."""
    good = {"order_id": "K-G1", "customer_id": "C1", "created_at": "2026-09-01T10:00:00Z",
            "updated_at": "2026-09-01T10:00:00Z", "status": "confirmed",
            "currency": "EUR", "total_amount": "30.00"}
    bad = {"order_id": "K-B1", "customer_id": "C1", "created_at": "2026-09-01T10:00:00Z",
           "updated_at": "2026-09-01T10:00:00Z", "status": "confirmed",
           "currency": "XYZ", "total_amount": "999.00"}
    payments = [
        {"payment_id": "P-G1", "order_id": "K-G1", "paid_at": "2026-09-01T10:01:00Z",
         "method": "card", "status": "captured", "amount": "30.00"},
        {"payment_id": "P-B1", "order_id": "K-B1", "paid_at": "2026-09-01T10:01:00Z",
         "method": "card", "status": "captured", "amount": "999.00"},
    ]
    customer = {"customer_id": "C1", "name": "Ana", "country": "ES", "signup_date": "2025-01-01"}
    write_day(tmp_path / "inbox", "2026-09-01", [good, bad], payments, [customer])
    run(tmp_path / "inbox", REFERENCE, tmp_path / "out")
    rows = read_csv(tmp_path / "out" / "daily_sales.csv")
    assert len(rows) == 1
    assert float(rows[0]["gross_amount"]) == pytest.approx(30.00, abs=0.005)
    assert "K-B1" in {r["record_id"] for r in read_csv(tmp_path / "out" / "rejected.csv")}


# Unitario (fixture)
def test_metric_date_uses_madrid_timezone(tmp_path):
    """daily_customer_metrics: un pedido a las 23:30 UTC del 09-01 cuenta el 09-02
    en Europe/Madrid, igual que daily_sales (verano, UTC+2)."""
    order = {"order_id": "K-MTZ1", "customer_id": "C1", "created_at": "2026-09-01T23:30:00Z",
             "updated_at": "2026-09-01T23:30:00Z", "status": "confirmed",
             "currency": "EUR", "total_amount": "10.00"}
    payment = {"payment_id": "P-MTZ1", "order_id": "K-MTZ1", "paid_at": "2026-09-01T23:31:00Z",
               "method": "card", "status": "captured", "amount": "10.00"}
    customer = {"customer_id": "C1", "name": "Ana", "country": "ES", "signup_date": "2025-01-01"}
    write_day(tmp_path / "inbox", "2026-09-01", [order], [payment], [customer])
    run(tmp_path / "inbox", REFERENCE, tmp_path / "out")
    rows = read_csv(tmp_path / "out" / "daily_customer_metrics.csv")
    assert len(rows) == 1
    assert rows[0]["metric_date"] == "2026-09-02"
    assert rows[0]["last_purchase_date"] == "2026-09-02"


# Unitario (fixture)
def test_metrics_empty_country_is_unknown(tmp_path):
    """daily_customer_metrics: un cliente con el país vacío sale como UNKNOWN,
    coherente con daily_sales (país no informado → UNKNOWN)."""
    order = {"order_id": "K-MUC1", "customer_id": "C1", "created_at": "2026-09-01T10:00:00Z",
             "updated_at": "2026-09-01T10:00:00Z", "status": "confirmed",
             "currency": "EUR", "total_amount": "25.00"}
    payment = {"payment_id": "P-MUC1", "order_id": "K-MUC1", "paid_at": "2026-09-01T10:01:00Z",
               "method": "card", "status": "captured", "amount": "25.00"}
    customer = {"customer_id": "C1", "name": "Ana", "country": "", "signup_date": "2025-01-01"}
    write_day(tmp_path / "inbox", "2026-09-01", [order], [payment], [customer])
    run(tmp_path / "inbox", REFERENCE, tmp_path / "out")
    rows = read_csv(tmp_path / "out" / "daily_customer_metrics.csv")
    assert len(rows) == 1
    assert rows[0]["country"] == "UNKNOWN"


# ---------------------------------------------------------------------------
# Helpers para los tests nuevos
# ---------------------------------------------------------------------------

ALL_DAYS = [f"2026-09-0{i}" for i in range(1, 8)]


def full_inbox(tmp_path):
    """Copia de los 7 días en tmp_path/inbox."""
    inbox = tmp_path / "inbox"
    for day in ALL_DAYS:
        src = INBOX / day
        if not src.exists():
            continue
        dst = inbox / day
        dst.mkdir(parents=True)
        for f in src.iterdir():
            (dst / f.name).write_bytes(f.read_bytes())
    return inbox


def write_refunds(inbox, day, refunds):
    folder = inbox / day
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "refunds.json").write_text(json.dumps(refunds), encoding="utf-8")


def run_full(tmp_path):
    inbox = full_inbox(tmp_path)
    run(inbox, REFERENCE, tmp_path / "out")
    return tmp_path / "out"


def metrics(out):
    return read_csv(out / "daily_customer_metrics.csv")


def find_row(rows, metric_date, customer_id):
    return next((r for r in rows if r["metric_date"] == metric_date and r["customer_id"] == customer_id), None)


# ---------------------------------------------------------------------------
# Sección 1 · Ingesta de devoluciones
# ---------------------------------------------------------------------------

# Integración (inbox real)
def test_load_refunds(tmp_path):
    """La ingesta carga las 32 devoluciones de los días 04-07 sin limpiar; R-1006 llega dos
    veces y en stg_refunds queda una sola."""
    out = run_full(tmp_path)
    db = sqlite3.connect(out / "warehouse.db")
    total = db.execute("SELECT COUNT(*) FROM raw_refunds").fetchone()[0]
    raw = db.execute("SELECT COUNT(*) FROM raw_refunds WHERE refund_id='R-1006'").fetchone()[0]
    used = db.execute("SELECT COUNT(*) FROM stg_refunds WHERE refund_id='R-1006'").fetchone()[0]
    db.close()
    assert total == 32
    assert raw == 2
    assert used == 1


# Unitario (fixture)
def test_missing_refunds_file(tmp_path):
    """Un día sin refunds.json no provoca error ni filas espurias."""
    order = {"order_id": "K-X1", "customer_id": "C1", "created_at": "2026-09-01T10:00:00Z",
             "updated_at": "2026-09-01T10:00:00Z", "status": "confirmed", "currency": "EUR",
             "total_amount": "10.00"}
    payment = {"payment_id": "P-X1", "order_id": "K-X1", "paid_at": "2026-09-01T10:01:00Z",
               "method": "card", "status": "captured", "amount": "10.00"}
    customer = {"customer_id": "C1", "name": "Ana", "country": "ES", "signup_date": "2025-01-01"}
    # No refunds.json written
    write_day(tmp_path / "inbox", "2026-09-01", [order], [payment], [customer])
    run(tmp_path / "inbox", REFERENCE, tmp_path / "out")
    rows = metrics(tmp_path / "out")
    assert len(rows) == 1
    assert rows[0]["refunds_count"] == "0"


# ---------------------------------------------------------------------------
# Sección 2 · Staging y rechazo
# ---------------------------------------------------------------------------

# Integración (inbox real)
def test_staging_refunds(tmp_path):
    """stg_refunds convierte los importes a EUR mediante ref_fx_rates."""
    out = run_full(tmp_path)
    db = sqlite3.connect(out / "warehouse.db")
    # R-1017: GBP 33.62 × 1.17 = 39.34
    row = db.execute("SELECT amount_eur FROM stg_refunds WHERE refund_id='R-1017'").fetchone()
    db.close()
    assert row is not None, "R-1017 no está en stg_refunds"
    assert abs(row[0] - 39.34) < 0.005, f"R-1017 esperaba 39.34 EUR, fue {row[0]}"


# Unitario (fixture)
def test_staging_rejected(tmp_path):
    """Dos casos de rechazo: order_id inexistente, importe nulo.
    El campo currency del refund se ignora (D5): un refund con currency=XYZ
    sobre un pedido EUR válido NO se rechaza."""
    order = {"order_id": "K-R1", "customer_id": "C1", "created_at": "2026-09-01T10:00:00Z",
             "updated_at": "2026-09-01T10:00:00Z", "status": "confirmed", "currency": "EUR",
             "total_amount": "50.00"}
    payment = {"payment_id": "P-R1", "order_id": "K-R1", "paid_at": "2026-09-01T10:01:00Z",
               "method": "card", "status": "captured", "amount": "50.00"}
    customer = {"customer_id": "C1", "name": "Ana", "country": "ES", "signup_date": "2025-01-01"}
    write_day(tmp_path / "inbox", "2026-09-01", [order], [payment], [customer])
    write_refunds(tmp_path / "inbox", "2026-09-01", [
        {"refund_id": "R-BAD1", "order_id": "K-NOTEXIST", "refunded_at": "2026-09-01T11:00:00Z",
         "amount": 10.0, "currency": "EUR"},
        {"refund_id": "R-OK", "order_id": "K-R1", "refunded_at": "2026-09-01T11:00:00Z",
         "amount": 5.0, "currency": "XYZ"},  # currency ignorado; usa EUR del pedido → aceptado
        {"refund_id": "R-BAD3", "order_id": "K-R1", "refunded_at": "2026-09-01T11:00:00Z",
         "amount": None, "currency": "EUR"},
    ])
    run(tmp_path / "inbox", REFERENCE, tmp_path / "out")
    rejected = read_csv(tmp_path / "out" / "rejected.csv")
    ids = {r["record_id"] for r in rejected}
    assert "R-BAD1" in ids, "R-BAD1 (order_id inexistente) debe rechazarse"
    assert "R-OK" not in ids, "R-OK (currency del refund ignorada, pedido EUR válido) NO debe rechazarse"
    assert "R-BAD3" in ids, "R-BAD3 (importe nulo) debe rechazarse"


# Unitario (fixture) — no hay caso real en data/inbox/
def test_negative_amount_rejected(tmp_path):
    """R-NEG con amount=-5.00 sobre pedido confirmado va a rejected; no suma a refunded_amount.
    Falla si R-NEG no aparece en rejected.csv, aparece con reason incorrecta,
    o su importe aparece en daily_customer_metrics."""
    order = {"order_id": "K-NEG1", "customer_id": "C1", "created_at": "2026-09-01T10:00:00Z",
             "updated_at": "2026-09-01T10:00:00Z", "status": "confirmed", "currency": "EUR",
             "total_amount": "50.00"}
    payment = {"payment_id": "P-NEG1", "order_id": "K-NEG1", "paid_at": "2026-09-01T10:01:00Z",
               "method": "card", "status": "captured", "amount": "50.00"}
    customer = {"customer_id": "C1", "name": "Ana", "country": "ES", "signup_date": "2025-01-01"}
    write_day(tmp_path / "inbox", "2026-09-01", [order], [payment], [customer])
    write_refunds(tmp_path / "inbox", "2026-09-01", [
        {"refund_id": "R-NEG", "order_id": "K-NEG1", "refunded_at": "2026-09-01T11:00:00Z",
         "amount": -5.0, "currency": "EUR"},
    ])
    run(tmp_path / "inbox", REFERENCE, tmp_path / "out")
    rejected = read_csv(tmp_path / "out" / "rejected.csv")
    rej = {r["record_id"]: r["reason"] for r in rejected}
    assert "R-NEG" in rej, "R-NEG (importe negativo) debe aparecer en rejected.csv"
    assert rej["R-NEG"] == "invalid amount: negative", \
        f"reason incorrecta: {rej['R-NEG']!r}"
    row = find_row(metrics(tmp_path / "out"), "2026-09-01", "C1")
    assert row is None or row["refunded_amount"] == "0.00", \
        f"R-NEG no debe sumar a refunded_amount, fue {row['refunded_amount'] if row else 'N/A'}"


# Unitario (fixture) — no hay caso real en data/inbox/
def test_refund_before_order_rejected(tmp_path):
    """R-EARLY con refunded_at anterior a created_at del pedido va a rejected.
    Falla si no aparece en rejected.csv, aparece con reason incorrecta,
    o su importe aparece en daily_customer_metrics."""
    order = {"order_id": "K-EARLY1", "customer_id": "C1", "created_at": "2026-09-03T10:00:00Z",
             "updated_at": "2026-09-03T10:00:00Z", "status": "confirmed", "currency": "EUR",
             "total_amount": "50.00"}
    payment = {"payment_id": "P-EARLY1", "order_id": "K-EARLY1", "paid_at": "2026-09-03T10:01:00Z",
               "method": "card", "status": "captured", "amount": "50.00"}
    customer = {"customer_id": "C1", "name": "Ana", "country": "ES", "signup_date": "2025-01-01"}
    write_day(tmp_path / "inbox", "2026-09-03", [order], [payment], [customer])
    write_refunds(tmp_path / "inbox", "2026-09-03", [
        {"refund_id": "R-EARLY", "order_id": "K-EARLY1",
         "refunded_at": "2026-09-02T10:00:00Z",  # día anterior al pedido
         "amount": 10.0, "currency": "EUR"},
    ])
    run(tmp_path / "inbox", REFERENCE, tmp_path / "out")
    rejected = read_csv(tmp_path / "out" / "rejected.csv")
    rej = {r["record_id"]: r["reason"] for r in rejected}
    assert "R-EARLY" in rej, "R-EARLY (refunded_at < created_at) debe aparecer en rejected.csv"
    assert rej["R-EARLY"] == "refund before order: K-EARLY1", \
        f"reason incorrecta: {rej['R-EARLY']!r}"
    row = find_row(metrics(tmp_path / "out"), "2026-09-02", "C1")
    assert row is None or row["refunded_amount"] == "0.00", \
        f"R-EARLY no debe sumar a refunded_amount, fue {row['refunded_amount'] if row else 'N/A'}"


# Unitario (fixture) — no hay caso real en data/inbox/
def test_refund_future_date_rejected(tmp_path):
    """R-FUTURE con refunded_at posterior a la fecha de proceso va a rejected.
    Fecha de proceso = MAX(_day) = 2026-09-01 (única carpeta). Refund con refunded_at = 2026-09-02.
    Falla si no aparece en rejected.csv, aparece con reason incorrecta,
    o su importe aparece en daily_customer_metrics."""
    order = {"order_id": "K-FUT1", "customer_id": "C1", "created_at": "2026-09-01T10:00:00Z",
             "updated_at": "2026-09-01T10:00:00Z", "status": "confirmed", "currency": "EUR",
             "total_amount": "50.00"}
    payment = {"payment_id": "P-FUT1", "order_id": "K-FUT1", "paid_at": "2026-09-01T10:01:00Z",
               "method": "card", "status": "captured", "amount": "50.00"}
    customer = {"customer_id": "C1", "name": "Ana", "country": "ES", "signup_date": "2025-01-01"}
    write_day(tmp_path / "inbox", "2026-09-01", [order], [payment], [customer])
    write_refunds(tmp_path / "inbox", "2026-09-01", [
        {"refund_id": "R-FUTURE", "order_id": "K-FUT1",
         "refunded_at": "2026-09-02T10:00:00Z",  # posterior a MAX(created_at)=2026-09-01
         "amount": 10.0, "currency": "EUR"},
    ])
    run(tmp_path / "inbox", REFERENCE, tmp_path / "out")
    rejected = read_csv(tmp_path / "out" / "rejected.csv")
    rej = {r["record_id"]: r["reason"] for r in rejected}
    assert "R-FUTURE" in rej, "R-FUTURE (fecha futura) debe aparecer en rejected.csv"
    assert rej["R-FUTURE"] == "refund date in the future: K-FUT1", \
        f"reason incorrecta: {rej['R-FUTURE']!r}"
    row = find_row(metrics(tmp_path / "out"), "2026-09-02", "C1")
    assert row is None or row["refunded_amount"] == "0.00", \
        f"R-FUTURE no debe sumar a refunded_amount, fue {row['refunded_amount'] if row else 'N/A'}"


# Integración (inbox real)
def test_refund_on_cancelled_order(tmp_path):
    """D8: R-1005 (K-10149, cancelled) debe estar en rejected.csv con la razón
    correcta y NO debe generar ningún refunded_amount para C014 el 2026-09-05."""
    out = run_full(tmp_path)
    rejected = read_csv(out / "rejected.csv")
    # R-1005 rechazada con la razón de 'pedido no confirmado'
    r1005 = [r for r in rejected if r["record_id"] == "R-1005"]
    assert r1005, "R-1005 debe aparecer en rejected.csv"
    assert r1005[0]["reason"] == "order not confirmed: K-10149 (status=cancelled)", \
        f"razón incorrecta: {r1005[0]['reason']}"
    # R-1003 mantiene su razón distinta (pedido inexistente)
    r1003 = [r for r in rejected if r["record_id"] == "R-1003"]
    assert r1003, "R-1003 debe seguir apareciendo en rejected.csv"
    assert r1003[0]["reason"] == "order not found: K-19999", \
        f"la razón de R-1003 cambió: {r1003[0]['reason']}"
    # C014 el 09-05 no tiene pedido confirmado ni refund válido: la fila NO debe existir.
    # Si R-1005 se colara, aparecería con refunded_amount=75.
    m = metrics(out)
    c014_05 = find_row(m, "2026-09-05", "C014")
    assert c014_05 is None, \
        f"C014 NO debe tener fila el 2026-09-05 (R-1005 rechazada); fue {c014_05}"


# ---------------------------------------------------------------------------
# Sección 3 · Tabla daily_customer_metrics
# ---------------------------------------------------------------------------

# Integración (inbox real)
def test_daily_customer_metrics(tmp_path):
    """C011 el 2026-09-04: orders_count=1, gross=49.04, refunded=20.00, net=29.04."""
    out = run_full(tmp_path)
    row = find_row(metrics(out), "2026-09-04", "C011")
    assert row is not None
    assert row["orders_count"] == "1"
    assert row["gross_amount"] == "49.04"
    assert row["refunded_amount"] == "20.00"
    assert row["net_amount"] == "29.04"
    assert row["refunds_count"] == "1"


# Integración (inbox real)
def test_refund_date_attribution(tmp_path):
    """R-1001 (refunded_at=2026-09-04) debe atribuirse al 2026-09-04, no al 2026-09-03 (fecha del pedido)."""
    out = run_full(tmp_path)
    m = metrics(out)
    row_04 = find_row(m, "2026-09-04", "C011")
    row_03 = find_row(m, "2026-09-03", "C011")
    # R-1001 debe caer en el día del evento (09-04). C011 solo tiene R-1001 ese día,
    # así que el importe devuelto es exactamente 20.00 EUR y hay 1 devolución.
    assert row_04 is not None, "C011 debe tener fila el 2026-09-04"
    assert float(row_04["refunded_amount"]) == pytest.approx(20.00, abs=0.005), \
        f"refunded_amount de C011 el 2026-09-04 debe ser 20.00 (R-1001); fue {row_04['refunded_amount']}"
    assert row_04["refunds_count"] == "1", \
        f"C011 el 2026-09-04 debe tener refunds_count=1; fue {row_04['refunds_count']}"
    # C011 compró el 09-03 (K-10036 + K-10068), así que la fila existe sí o sí;
    # su refunded_amount debe ser 0 porque R-1001 ocurrió el 09-04, no ese día.
    assert row_03 is not None, "C011 debe tener fila el 2026-09-03 (compró K-10036 + K-10068)"
    assert float(row_03["refunded_amount"]) == 0.00, \
        "refunded_amount de C011 el 2026-09-03 debe ser 0 (R-1001 ocurrió el 09-04)"


# Integración (inbox real)
def test_multi_refunds_no_join_multiplication(tmp_path):
    """K-10068 (2 devoluciones) no debe multiplicar los pedidos de C011 el 2026-09-03.
    C011 tiene 2 pedidos ese día (K-10036 + K-10068); orders_count debe ser exactamente 2,
    no 4 (lo que ocurriría si el join con 2 devoluciones duplicara las filas)."""
    out = run_full(tmp_path)
    m = metrics(out)
    row_03 = find_row(m, "2026-09-03", "C011")
    assert row_03 is not None
    assert row_03["orders_count"] == "2", \
        f"C011 el 09-03 debe tener 2 pedidos (K-10036 + K-10068); fue {row_03['orders_count']}"
    # gross = 166.71 + 89.90 = 256.61 EUR; si el join multiplicara, sería 513.22
    assert float(row_03["gross_amount"]) == pytest.approx(256.61, abs=0.005), \
        f"gross_amount debe ser 256.61 (no duplicado); fue {row_03['gross_amount']}"


# Integración (inbox real)
def test_cross_day_order_dedup(tmp_path):
    """K-10060 aparece en las carpetas 09-02 y 09-03 con created_at=09-02;
    tras deduplicar debe contarse una sola vez, atribuido a su fecha de pedido (09-02),
    y NO debe crear una segunda fila para C021 el 09-03."""
    out = run_full(tmp_path)
    m = metrics(out)
    row_c021_02 = find_row(m, "2026-09-02", "C021")
    row_c021_03 = find_row(m, "2026-09-03", "C021")
    assert row_c021_02 is not None, "C021 debe tener fila el 2026-09-02 (K-10060)"
    # K-10060 GBP 67.25 × 1.17 = 78.68, contado una sola vez
    assert float(row_c021_02["gross_amount"]) == pytest.approx(78.68, abs=0.005), \
        f"K-10060 debe aparecer una vez con gross 78.68; fue {row_c021_02['gross_amount']}"
    # C021 no tiene pedido (created_at) ni refund el 09-03: la fila NO debe existir.
    # Si el dedup fallara y K-10060 se re-contara en su carpeta del 09-03, aparecería.
    assert row_c021_03 is None, \
        f"C021 NO debe tener fila el 2026-09-03 (K-10060 pertenece al 09-02); fue {row_c021_03}"


# Integración (inbox real)
def test_cancelled_order_excluded(tmp_path):
    """K-10149 (C014) está confirmed el 09-04 y cancelled el 09-05.
    Tras deduplicar por el updated_at más reciente solo sobrevive la versión cancelled,
    así que NO debe contar en orders_count ni gross_amount de C014 el 09-04."""
    out = run_full(tmp_path)
    db = sqlite3.connect(out / "warehouse.db")
    # Tras el fix: stg_orders conserva solo la última versión (cancelled)
    rows = db.execute("SELECT status FROM stg_orders WHERE order_id='K-10149'").fetchall()
    db.close()
    statuses = {r[0] for r in rows}
    assert statuses == {"cancelled"}, \
        f"K-10149 debe tener solo estado 'cancelled' tras deduplicar; fue {statuses}"
    # C014 el 09-04 tiene K-10082 (23.74) + K-10087 (220.45) = 244.19 EUR confirmados.
    # K-10149 (75.00, cancelado) NO debe sumar ni contar.
    m = metrics(out)
    c014_04 = find_row(m, "2026-09-04", "C014")
    assert c014_04 is not None, "C014 debe tener fila el 2026-09-04 (K-10082 + K-10087)"
    assert c014_04["orders_count"] == "2", \
        f"C014 el 09-04 debe contar 2 pedidos confirmados (no K-10149); fue {c014_04['orders_count']}"
    assert float(c014_04["gross_amount"]) == pytest.approx(244.19, abs=0.005), \
        f"gross debe ser 244.19 (K-10149 excluido); fue {c014_04['gross_amount']}"


# Integración (inbox real)
def test_refund_currency_conversion(tmp_path):
    """R-1017 (GBP 33.62 × 1.17 = 39.34) y R-1004 (USD 60.00 × 0.92 = 55.20) convertidas correctamente."""
    out = run_full(tmp_path)
    m = metrics(out)
    # R-1017: C021, refunded_at 2026-09-04
    row_r1017 = find_row(m, "2026-09-04", "C021")
    assert row_r1017 is not None
    assert float(row_r1017["refunded_amount"]) == pytest.approx(39.34, abs=0.005), \
        f"R-1017 debe ser 39.34 EUR, fue {row_r1017['refunded_amount']}"
    # R-1004: cliente de K-10148. Se obtiene de la base de datos
    db = sqlite3.connect(out / "warehouse.db")
    cid = db.execute("SELECT customer_id FROM stg_orders WHERE order_id='K-10148'").fetchone()[0]
    db.close()
    row_r1004 = find_row(m, "2026-09-05", cid)
    assert row_r1004 is not None
    assert float(row_r1004["refunded_amount"]) == pytest.approx(55.20, abs=0.005), \
        f"R-1004 debe ser 55.20 EUR, fue {row_r1004['refunded_amount']}"


# Unitario (fixture)
def test_unknown_country(tmp_path):
    """Un cliente que no está en customers.csv obtiene country=UNKNOWN."""
    order = {"order_id": "K-UNK1", "customer_id": "C999", "created_at": "2026-09-01T10:00:00Z",
             "updated_at": "2026-09-01T10:00:00Z", "status": "confirmed", "currency": "EUR",
             "total_amount": "85.00"}
    payment = {"payment_id": "P-UNK1", "order_id": "K-UNK1", "paid_at": "2026-09-01T10:01:00Z",
               "method": "card", "status": "captured", "amount": "85.00"}
    customer = {"customer_id": "C1", "name": "Ana", "country": "ES", "signup_date": "2025-01-01"}
    write_day(tmp_path / "inbox", "2026-09-01", [order], [payment], [customer])
    run(tmp_path / "inbox", REFERENCE, tmp_path / "out")
    row = find_row(metrics(tmp_path / "out"), "2026-09-01", "C999")
    assert row is not None, "debe existir fila para el cliente desconocido"
    assert row["country"] == "UNKNOWN", f"esperaba UNKNOWN, fue {row['country']}"


# Unitario (fixture)
def test_last_purchase_date_global(tmp_path):
    """Día de solo-devolución: last_purchase_date muestra la compra previa, no NULL."""
    # Día A: pedido
    order_a = {"order_id": "K-LPD1", "customer_id": "C77", "created_at": "2026-09-01T10:00:00Z",
               "updated_at": "2026-09-01T10:00:00Z", "status": "confirmed", "currency": "EUR",
               "total_amount": "50.00"}
    pay_a = {"payment_id": "P-LPD1", "order_id": "K-LPD1", "paid_at": "2026-09-01T10:01:00Z",
             "method": "card", "status": "captured", "amount": "50.00"}
    cust = {"customer_id": "C77", "name": "Test", "country": "ES", "signup_date": "2025-01-01"}
    write_day(tmp_path / "inbox", "2026-09-01", [order_a], [pay_a], [cust])
    # Día B: solo devolución (sin pedido para C77)
    order_b = {"order_id": "K-LPD2", "customer_id": "C88", "created_at": "2026-09-02T10:00:00Z",
               "updated_at": "2026-09-02T10:00:00Z", "status": "confirmed", "currency": "EUR",
               "total_amount": "10.00"}
    pay_b = {"payment_id": "P-LPD2", "order_id": "K-LPD2", "paid_at": "2026-09-02T10:01:00Z",
             "method": "card", "status": "captured", "amount": "10.00"}
    cust2 = {"customer_id": "C88", "name": "Other", "country": "FR", "signup_date": "2025-01-01"}
    write_day(tmp_path / "inbox", "2026-09-02", [order_b], [pay_b], [cust2])
    write_refunds(tmp_path / "inbox", "2026-09-02", [
        {"refund_id": "R-LPD1", "order_id": "K-LPD1", "refunded_at": "2026-09-02T11:00:00Z",
         "amount": 10.0, "currency": "EUR"}
    ])
    run(tmp_path / "inbox", REFERENCE, tmp_path / "out")
    row = find_row(metrics(tmp_path / "out"), "2026-09-02", "C77")
    assert row is not None, "debe existir la fila de solo-devolución de C77 el día B"
    assert row["orders_count"] == "0", "orders_count debe ser 0 en un día de solo-devolución"
    assert row["last_purchase_date"] == "2026-09-01", \
        f"last_purchase_date debe ser 2026-09-01 (compra previa), fue {row['last_purchase_date']}"


# Integración (inbox real)
def test_rounding_consistency(tmp_path):
    """K-10060/R-1017: net_amount = gross_amount - refunded_amount con coherencia a 2 decimales."""
    out = run_full(tmp_path)
    row = find_row(metrics(out), "2026-09-04", "C021")
    assert row is not None
    gross = float(row["gross_amount"])
    refunded = float(row["refunded_amount"])
    net = float(row["net_amount"])
    assert abs(net - round(gross - refunded, 2)) < 0.001, \
        f"net_amount {net} != gross {gross} - refunded {refunded}"
    # R-1017 en concreto: GBP 33.62 × 1.17 = 39.34
    assert refunded == pytest.approx(39.34, abs=0.005)


# Integración (inbox real)
def test_negative_net_amount(tmp_path):
    """C030 el 2026-09-06: orders_count=0, gross=0.00, net=-72.62 (R-1027, comportamiento aceptado)."""
    out = run_full(tmp_path)
    row = find_row(metrics(out), "2026-09-06", "C030")
    assert row is not None, "debe existir la fila (2026-09-06, C030)"
    assert row["orders_count"] == "0", "orders_count debe ser 0 (día de solo-devolución)"
    assert row["gross_amount"] == "0.00", f"gross_amount debe ser 0.00, fue {row['gross_amount']}"
    assert float(row["net_amount"]) == pytest.approx(-72.62, abs=0.005), \
        f"net_amount debe ser -72.62, fue {row['net_amount']}"


# ---------------------------------------------------------------------------
# Sección 4 · Exportación de los tres ficheros nuevos
# ---------------------------------------------------------------------------

# Integración (inbox real)
def test_output_format(tmp_path):
    """Las fechas deben ser AAAA-MM-DD y los importes usar punto decimal con 2 decimales."""
    out = run_full(tmp_path)
    for row in metrics(out):
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", row["metric_date"]), \
            f"error de formato en metric_date: {row['metric_date']}"
        if row["last_purchase_date"]:
            assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", row["last_purchase_date"]), \
                f"error de formato en last_purchase_date: {row['last_purchase_date']}"
        for col in ("gross_amount", "refunded_amount", "net_amount"):
            assert re.fullmatch(r"-?\d+\.\d{2}", row[col]), \
                f"error de formato en {col} de la fila {row['metric_date']}/{row['customer_id']}: {row[col]}"


# Unitario (fixture)
def test_rejected_header_only(tmp_path):
    """Cuando no hay devoluciones, rejected.csv debe tener solo la fila de cabecera."""
    order = {"order_id": "K-NH1", "customer_id": "C1", "created_at": "2026-09-01T10:00:00Z",
             "updated_at": "2026-09-01T10:00:00Z", "status": "confirmed", "currency": "EUR",
             "total_amount": "10.00"}
    payment = {"payment_id": "P-NH1", "order_id": "K-NH1", "paid_at": "2026-09-01T10:01:00Z",
               "method": "card", "status": "captured", "amount": "10.00"}
    customer = {"customer_id": "C1", "name": "Ana", "country": "ES", "signup_date": "2025-01-01"}
    write_day(tmp_path / "inbox", "2026-09-01", [order], [payment], [customer])
    run(tmp_path / "inbox", REFERENCE, tmp_path / "out")
    path = tmp_path / "out" / "rejected.csv"
    assert path.exists(), "rejected.csv debe crearse siempre"
    rows = read_csv(path)
    assert rows == [], f"rejected.csv no debe tener filas de datos, se encontraron {len(rows)}"
    # Verificar también que la cabecera es correcta
    header = path.read_text(encoding="utf-8").splitlines()[0]
    assert header == "source,record_id,reason", f"cabecera incorrecta: {header}"


# ---------------------------------------------------------------------------
# Sección 5 · Informe de calidad
# ---------------------------------------------------------------------------

# Unitario (fixture)
def test_quality_report(tmp_path):
    """quality_report.json tiene exactamente 3 controles; los dos primeros pasan con datos limpios."""
    order = {"order_id": "K-QR1", "customer_id": "C1", "created_at": "2026-09-01T10:00:00Z",
             "updated_at": "2026-09-01T10:00:00Z", "status": "confirmed", "currency": "EUR",
             "total_amount": "50.00"}
    payment = {"payment_id": "P-QR1", "order_id": "K-QR1", "paid_at": "2026-09-01T10:01:00Z",
               "method": "card", "status": "captured", "amount": "50.00"}
    customer = {"customer_id": "C1", "name": "Ana", "country": "ES", "signup_date": "2025-01-01"}
    write_day(tmp_path / "inbox", "2026-09-01", [order], [payment], [customer])
    write_refunds(tmp_path / "inbox", "2026-09-01", [
        {"refund_id": "R-QR1", "order_id": "K-QR1", "refunded_at": "2026-09-01T11:00:00Z",
         "amount": 10.0, "currency": "EUR"},  # 10 <= 50, todos los controles pasan
    ])
    run(tmp_path / "inbox", REFERENCE, tmp_path / "out")
    report = json.loads((tmp_path / "out" / "quality_report.json").read_text(encoding="utf-8"))
    assert len(report["checks"]) == 3, f"se esperaban 3 controles, hubo {len(report['checks'])}"
    for check in report["checks"]:
        assert check["passed"] is True, f"el control {check['name']} debe pasar con datos limpios"
        assert check["failed_records"] == 0


# Unitario (fixture)
def test_quality_report_fail(tmp_path):
    """Los tres controles fallan si las tablas de salida son incoherentes. El pipeline ya
    rechaza estos casos, así que las tablas se construyen a mano."""
    conn = sqlite3.connect(":memory:")
    conn.executescript("""
        CREATE TABLE daily_customer_metrics (customer_id, gross_amount REAL, refunded_amount REAL, net_amount REAL);
        INSERT INTO daily_customer_metrics VALUES ('C1', 10.0, 20.0, 5.0);
        CREATE TABLE stg_sales (order_id, total_amount REAL);
        INSERT INTO stg_sales VALUES ('K-QF1', 10.0);
        CREATE TABLE stg_refunds (order_id, amount REAL);
        INSERT INTO stg_refunds VALUES ('K-QF1', 20.0);
    """)
    _write_quality_report(conn, tmp_path)
    conn.close()
    report = json.loads((tmp_path / "quality_report.json").read_text(encoding="utf-8"))
    assert report["checks"] == [
        {"name": "net_equals_gross_minus_refunded", "passed": False, "failed_records": 1},
        {"name": "refunded_not_exceeds_gross", "passed": False, "failed_records": 1},
        {"name": "refunded_not_exceeds_order", "passed": False, "failed_records": 1},
    ]


# Integración (inbox real)
def test_quality_refund_exceeds_order(tmp_path):
    """D14: con los 10 días, los excesos de K-10148 y K-10155 ya están rechazados, así que
    los tres controles pasan con 0 infractores."""
    run(all_days_inbox(tmp_path), REFERENCE, tmp_path / "out")
    report = json.loads((tmp_path / "out" / "quality_report.json").read_text(encoding="utf-8"))
    assert report["checks"] == [
        {"name": "net_equals_gross_minus_refunded", "passed": True, "failed_records": 0},
        {"name": "refunded_not_exceeds_gross", "passed": True, "failed_records": 0},
        {"name": "refunded_not_exceeds_order", "passed": True, "failed_records": 0},
    ]


# ---------------------------------------------------------------------------
# Sección 6 · Tests de integración y oráculo
# ---------------------------------------------------------------------------

# Unitario (fixture)
def test_pipeline_idempotent(tmp_path):
    """Ejecutar el pipeline dos veces produce salidas idénticas byte a byte en los 3 ficheros nuevos."""
    order = {"order_id": "K-ID1", "customer_id": "C1", "created_at": "2026-09-01T10:00:00Z",
             "updated_at": "2026-09-01T10:00:00Z", "status": "confirmed", "currency": "EUR",
             "total_amount": "50.00"}
    payment = {"payment_id": "P-ID1", "order_id": "K-ID1", "paid_at": "2026-09-01T10:01:00Z",
               "method": "card", "status": "captured", "amount": "50.00"}
    customer = {"customer_id": "C1", "name": "Ana", "country": "ES", "signup_date": "2025-01-01"}
    inbox = tmp_path / "inbox"
    write_day(inbox, "2026-09-01", [order], [payment], [customer])
    write_refunds(inbox, "2026-09-01", [
        {"refund_id": "R-ID1", "order_id": "K-ID1", "refunded_at": "2026-09-01T11:00:00Z",
         "amount": 10.0, "currency": "EUR"}
    ])
    out = tmp_path / "out"
    run(inbox, REFERENCE, out)
    files = {f: (out / f).read_text(encoding="utf-8")
             for f in ("daily_customer_metrics.csv", "rejected.csv", "quality_report.json")}
    run(inbox, REFERENCE, out)
    for name, content in files.items():
        assert (out / name).read_text(encoding="utf-8") == content, \
            f"{name} difiere tras la segunda ejecución"


# ---------------------------------------------------------------------------
# Sección 4 · Nuevo formato de refunds.json (refund_amount) — datos reales
# ---------------------------------------------------------------------------
# Desde 2026-09-08 la tienda renombró el campo `amount` a `refund_amount` y
# añadió `reason`. R-1038 es una devolución real del día 08 (data/inbox/
# 2026-09-08/refunds.json): refund_amount 26.94 sobre el pedido K-10098, que es
# de C006, confirmed y en EUR (data/inbox/2026-09-05/orders.csv). Al ser EUR, la
# conversión es ×1.0 y amount_eur = 26.94 EUR exactos. El inbox se copia entero
# para que MAX(_day)=2026-09-10 y la devolución no se rechace por fecha (D12).

def all_days_inbox(tmp_path):
    """Copia de TODOS los días reales de data/inbox (incluye el nuevo formato, días 08–10)."""
    inbox = tmp_path / "inbox"
    for src in sorted(INBOX.iterdir()):
        if not src.is_dir():
            continue
        dst = inbox / src.name
        dst.mkdir(parents=True)
        for f in src.iterdir():
            (dst / f.name).write_bytes(f.read_bytes())
    return inbox


# Integración (inbox real)
def test_new_format_refund_in_staging(tmp_path):
    """R-1038 (formato nuevo, refund_amount 26.94 sobre K-10098 en EUR) llega a
    stg_refunds con amount_eur = 26.94. Falla si R-1038 no está en stg_refunds
    (hoy el pipeline revienta con KeyError: 'amount' al leer el nuevo formato)."""
    inbox = all_days_inbox(tmp_path)
    out = tmp_path / "out"
    run(inbox, REFERENCE, out)
    db = sqlite3.connect(out / "warehouse.db")
    row = db.execute("SELECT amount_eur FROM stg_refunds WHERE refund_id='R-1038'").fetchone()
    db.close()
    assert row is not None, "R-1038 no está en stg_refunds"
    assert row[0] == pytest.approx(26.94, abs=0.005), \
        f"R-1038 esperaba 26.94 EUR en stg_refunds, fue {row[0]}"


# Integración (inbox real)
def test_new_format_refund_in_daily_metrics(tmp_path):
    """La devolución R-1038 (formato nuevo) se atribuye a (2026-09-08, C006) en
    daily_customer_metrics: refunded_amount = 26.94 EUR y refunds_count = 1.
    C006 no tiene otras devoluciones ese día, así que el importe es exacto.
    Falla si la fila no existe o el importe/recuento no coincide."""
    inbox = all_days_inbox(tmp_path)
    out = tmp_path / "out"
    run(inbox, REFERENCE, out)
    row = find_row(metrics(out), "2026-09-08", "C006")
    assert row is not None, "falta la fila (2026-09-08, C006) en daily_customer_metrics"
    assert float(row["refunded_amount"]) == pytest.approx(26.94, abs=0.005), \
        f"C006 el 2026-09-08 esperaba 26.94 EUR devueltos, fue {row['refunded_amount']}"
    assert row["refunds_count"] == "1", \
        f"C006 el 2026-09-08 esperaba refunds_count=1, fue {row['refunds_count']}"


# Integración (inbox real)
def test_new_format_refund_currency_conversion(tmp_path):
    """R-1044 (formato nuevo) sobre K-10101, pedido en GBP: refund_amount 35.42 × 1.17
    = 41.44 EUR. Confirma que el importe del nuevo formato pasa por la conversión con la
    moneda del PEDIDO (GBP), no por la identidad EUR. Verificado contra
    data/inbox/2026-09-10/refunds.json y data/inbox/2026-09-05/orders.csv.
    Falla si R-1044 no está en stg_refunds o si amount_eur no es 41.44."""
    inbox = all_days_inbox(tmp_path)
    out = tmp_path / "out"
    run(inbox, REFERENCE, out)
    db = sqlite3.connect(out / "warehouse.db")
    row = db.execute("SELECT amount_eur FROM stg_refunds WHERE refund_id='R-1044'").fetchone()
    db.close()
    assert row is not None, "R-1044 no está en stg_refunds"
    assert row[0] == pytest.approx(41.44, abs=0.005), \
        f"R-1044 esperaba 41.44 EUR (35.42 GBP × 1.17), fue {row[0]}"


# Integración (inbox real)
def test_new_format_reason_ignored(tmp_path):
    """El campo `reason` del nuevo formato se ignora (design D2): una devolución que lo
    lleva (R-1038, reason 'cambio de opinión') se procesa con normalidad y `reason` no
    se filtra como columna a la salida de negocio daily_customer_metrics.csv.
    Falla si R-1038 no llega a stg_refunds o si `reason` aparece en la salida."""
    inbox = all_days_inbox(tmp_path)
    out = tmp_path / "out"
    run(inbox, REFERENCE, out)
    db = sqlite3.connect(out / "warehouse.db")
    row = db.execute("SELECT amount_eur FROM stg_refunds WHERE refund_id='R-1038'").fetchone()
    db.close()
    assert row is not None, "R-1038 (lleva reason) debería procesarse en stg_refunds"
    with open(out / "daily_customer_metrics.csv", encoding="utf-8", newline="") as fh:
        columns = csv.DictReader(fh).fieldnames
    assert "reason" not in columns, \
        f"'reason' no debe aparecer en daily_customer_metrics.csv; columnas: {columns}"


# Integración (inbox real)
def test_both_formats_coexist_old_figures_unchanged(tmp_path):
    """Escenario "Conviven ambos formatos": con el inbox completo (días 01–07 en
    formato `amount` y 08–10 en `refund_amount`), las cifras de los días en formato
    antiguo son idénticas a las que produce la suite sobre 01–07 aisladamente:
    R-1017 sigue siendo 39.34 EUR en stg_refunds (cf. test_staging_refunds) y C011
    el 2026-09-04 sigue teniendo refunded_amount 20.00 EUR (cf.
    test_refund_date_attribution). Falla si incluir los días nuevos altera las
    cifras antiguas."""
    inbox = all_days_inbox(tmp_path)
    out = tmp_path / "out"
    run(inbox, REFERENCE, out)
    db = sqlite3.connect(out / "warehouse.db")
    r1017 = db.execute("SELECT amount_eur FROM stg_refunds WHERE refund_id='R-1017'").fetchone()
    db.close()
    assert r1017 is not None, "R-1017 (formato antiguo) debería seguir en stg_refunds"
    assert r1017[0] == pytest.approx(39.34, abs=0.005), \
        f"R-1017 esperaba 39.34 EUR con ambos formatos, fue {r1017[0]}"
    row = find_row(metrics(out), "2026-09-04", "C011")
    assert row is not None, "falta la fila (2026-09-04, C011) con el inbox completo"
    assert float(row["refunded_amount"]) == pytest.approx(20.00, abs=0.005), \
        f"C011 el 2026-09-04 esperaba 20.00 EUR devueltos, fue {row['refunded_amount']}"


# ---------------------------------------------------------------------------
# Sección 8 · Ventas cobradas, exceso de devolución y registro de descartes (D14-D16)
# ---------------------------------------------------------------------------

def rejected_rows(out):
    return [(r["source"], r["record_id"], r["reason"]) for r in read_csv(out / "rejected.csv")]


def one_order_inbox(tmp_path, refunds, payment_status="captured", **order_fields):
    """Inbox de un día con el pedido K-1 (100.00 EUR, C1) y las devoluciones dadas."""
    order = {"order_id": "K-1", "customer_id": "C1", "created_at": "2026-09-01T10:00:00Z",
             "updated_at": "2026-09-01T10:00:00Z", "status": "confirmed", "currency": "EUR",
             "total_amount": "100.00", **order_fields}
    payment = {"payment_id": "P-1", "order_id": "K-1", "paid_at": "2026-09-01T10:01:00Z",
               "method": "card", "status": payment_status, "amount": order["total_amount"]}
    customer = {"customer_id": "C1", "name": "Ana", "country": "ES", "signup_date": "2025-01-01"}
    write_day(tmp_path / "inbox", "2026-09-01", [order], [payment], [customer])
    write_refunds(tmp_path / "inbox", "2026-09-01", [
        {"refund_id": rid, "order_id": "K-1", "refunded_at": f"2026-09-01T{hour}:00:00Z",
         "amount": amount, "currency": "EUR"} for rid, hour, amount in refunds])
    return tmp_path / "inbox"


# Integración (inbox real)
def test_unpaid_order_is_not_a_sale(tmp_path):
    """D15: K-10062 (99.00 EUR, sus dos pagos failed) no suma a C024 y queda en rejected."""
    out = run_full(tmp_path)
    row = find_row(metrics(out), "2026-09-02", "C024")
    assert row is not None
    assert row["orders_count"] == "1"
    assert float(row["gross_amount"]) == pytest.approx(197.51, abs=0.005)
    assert ("orders", "K-10062", "no captured payment") in rejected_rows(out)


# Integración (inbox real)
def test_metrics_match_daily_sales(tmp_path):
    """D15: por día y país, pedidos y bruto coinciden entre daily_customer_metrics y daily_sales."""
    run(all_days_inbox(tmp_path), REFERENCE, tmp_path / "out")
    sales = {(r["sales_date"], r["country"]): (int(r["orders_count"]), float(r["gross_amount"]))
             for r in read_csv(tmp_path / "out" / "daily_sales.csv")}
    totals = {}
    for r in metrics(tmp_path / "out"):
        if r["orders_count"] == "0":
            continue  # fila de solo devoluciones
        count, gross = totals.get((r["metric_date"], r["country"]), (0, 0.0))
        totals[r["metric_date"], r["country"]] = (count + int(r["orders_count"]),
                                                  gross + float(r["gross_amount"]))
    assert totals.keys() == sales.keys()
    for key, (count, gross) in sales.items():
        assert totals[key][0] == count, key
        assert totals[key][1] == pytest.approx(gross, abs=0.005), key
    assert sum(count for count, _ in sales.values()) == 213
    assert sum(gross for _, gross in sales.values()) == pytest.approx(25072.41, abs=0.005)


# Unitario (fixture) — no hay caso real en data/inbox/
def test_refund_on_unpaid_order_rejected(tmp_path):
    """D15: la devolución de un pedido sin cobrar se rechaza y no crea fila de métricas."""
    run(one_order_inbox(tmp_path, [("R-1", 11, 10.0)], payment_status="failed"),
        REFERENCE, tmp_path / "out")
    assert rejected_rows(tmp_path / "out") == [
        ("orders", "K-1", "no captured payment"),
        ("refunds", "R-1", "order not paid: K-1"),
    ]
    assert metrics(tmp_path / "out") == []


# Unitario (fixture) — no hay caso real en data/inbox/
def test_refund_on_rejected_order_rejected(tmp_path):
    """La devolución de un pedido en moneda desconocida no desaparece: se rechaza con él."""
    run(one_order_inbox(tmp_path, [("R-1", 11, 10.0)], currency="JPY"), REFERENCE, tmp_path / "out")
    assert rejected_rows(tmp_path / "out") == [
        ("orders", "K-1", "currency not found: JPY"),
        ("refunds", "R-1", "order rejected: K-1"),
    ]


# Integración (inbox real)
def test_excess_refunds_rejected(tmp_path):
    """D14: se rechaza la devolución que supera el pedido y se conserva la anterior.
    K-10148 (100 USD): R-1004 60 USD entra, R-1009 50 USD no.
    K-10155 (80 EUR): R-1013 70 EUR entra, R-1035 20 EUR no."""
    run(all_days_inbox(tmp_path), REFERENCE, tmp_path / "out")
    out = tmp_path / "out"
    excess = [r for r in rejected_rows(out) if r[2].startswith("refund exceeds order")]
    assert excess == [
        ("refunds", "R-1009", "refund exceeds order: K-10148"),
        ("refunds", "R-1035", "refund exceeds order: K-10155"),
    ]
    m = metrics(out)
    c022_05 = find_row(m, "2026-09-05", "C022")
    assert float(c022_05["refunded_amount"]) == pytest.approx(55.20, abs=0.005)
    c022_07 = find_row(m, "2026-09-07", "C022")
    assert float(c022_07["refunded_amount"]) == 0.0
    assert float(c022_07["net_amount"]) == pytest.approx(56.19, abs=0.005)
    # C026 solo tenía ese día la devolución R-1035: la fila no debe existir.
    assert find_row(m, "2026-09-09", "C026") is None


# Unitario (fixture)
def test_rejected_excess_does_not_consume_order(tmp_path):
    """D14: 70 entra, 40 no cabe en 100 y 30 completa el pedido justo: solo se rechaza la 40."""
    run(one_order_inbox(tmp_path, [("R-A", 13, 30.0), ("R-B", 12, 40.0), ("R-C", 11, 70.0)]),
        REFERENCE, tmp_path / "out")
    assert rejected_rows(tmp_path / "out") == [("refunds", "R-B", "refund exceeds order: K-1")]
    row = find_row(metrics(tmp_path / "out"), "2026-09-01", "C1")
    assert row["refunds_count"] == "2"
    assert float(row["refunded_amount"]) == pytest.approx(100.00, abs=0.005)


# Integración (inbox real)
def test_second_partial_refund_exact(tmp_path):
    """K-10068: la segunda devolución, R-1007 (15.50 EUR), cae el 2026-09-06 en C011."""
    row = find_row(metrics(run_full(tmp_path)), "2026-09-06", "C011")
    assert row is not None
    assert float(row["refunded_amount"]) == pytest.approx(15.50, abs=0.005)
    assert row["refunds_count"] == "1"
    assert row["orders_count"] == "2"
    assert float(row["net_amount"]) == pytest.approx(149.14, abs=0.005)


# Integración (inbox real)
def test_rejected_lists_every_unused_record(tmp_path):
    """D16: rejected.csv de los 10 días, completo: cancelados, sin cobrar, copias y devoluciones."""
    run(all_days_inbox(tmp_path), REFERENCE, tmp_path / "out")
    assert rejected_rows(tmp_path / "out") == [
        ("customers", "C005", "duplicate record"),
        ("orders", "K-10059", "duplicate record"),
        ("orders", "K-10060", "duplicate record"),
        ("orders", "K-10062", "no captured payment"),
        ("orders", "K-10149", "order cancelled"),
        ("orders", "K-10149", "superseded by newer version"),
        ("orders", "K-10151", "superseded by newer version"),
        ("orders", "K-10156", "duplicate record"),
        ("orders", "K-10213", "duplicate record"),
        ("orders", "K-10213", "superseded by newer version"),
        ("refunds", "R-1003", "order not found: K-19999"),
        ("refunds", "R-1005", "order not confirmed: K-10149 (status=cancelled)"),
        ("refunds", "R-1006", "duplicate record"),
        ("refunds", "R-1009", "refund exceeds order: K-10148"),
        ("refunds", "R-1034", "order not found: K-19998"),
        ("refunds", "R-1035", "refund exceeds order: K-10155"),
    ]
