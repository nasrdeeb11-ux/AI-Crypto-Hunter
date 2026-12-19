"""Persistent liquidity observations and forward-outcome evaluation.

Requires DATABASE_URL pointing to a PostgreSQL database (Neon Free is supported).
No trading or order placement is performed here.
"""
import json
import os
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
BINANCE_BASE = "https://data-api.binance.vision/api/v3"
HORIZONS_MINUTES = (5, 15, 30)


def database_configured():
    return bool(DATABASE_URL)


def _connect():
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL is not configured.")
    import psycopg
    return psycopg.connect(DATABASE_URL, connect_timeout=10, sslmode="require")


def initialize_database():
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS liquidity_observations (
                    id BIGSERIAL PRIMARY KEY,
                    observed_at TIMESTAMPTZ NOT NULL,
                    symbol TEXT NOT NULL,
                    mid DOUBLE PRECISION NOT NULL,
                    zones JSONB NOT NULL,
                    source TEXT NOT NULL,
                    capture_seconds DOUBLE PRECISION NOT NULL DEFAULT 0,
                    evaluations JSONB,
                    evaluated_at TIMESTAMPTZ
                )
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS liquidity_observations_symbol_time
                ON liquidity_observations (symbol, observed_at DESC)
            """)
        conn.commit()


def save_observation(snapshot):
    """Persist the three strongest zones from one synchronized depth capture."""
    zones = snapshot.get("strongest_zones") or []
    if not zones:
        return None
    now = datetime.now(timezone.utc)
    low, high = float(snapshot["low"]), float(snapshot["high"])
    count = max(1, len(snapshot.get("rows") or []))
    step = (high - low) / count
    normalized = []
    for zone in zones[:3]:
        price = float(zone["price"])
        normalized.append({
            "price": price,
            "lower": float(zone.get("lower", price - step / 2)),
            "upper": float(zone.get("upper", price + step / 2)),
            "side": str(zone.get("side", "UNKNOWN")),
            "notional": float(zone.get("notional", 0)),
            "persistence": float(zone.get("persistence", 0)),
        })
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO liquidity_observations
                (observed_at, symbol, mid, zones, source, capture_seconds)
                VALUES (%s, %s, %s, %s::jsonb, %s, %s)
                RETURNING id
            """, (
                now, str(snapshot["symbol"]), float(snapshot["mid"]),
                json.dumps(normalized), str(snapshot.get("source", "Binance Spot diff-depth")),
                float(snapshot.get("duration_seconds", 0)),
            ))
            row_id = cur.fetchone()[0]
        conn.commit()
    return row_id


def _fetch_forward_candles(symbol, start_ms, end_ms):
    query = urllib.parse.urlencode({
        "symbol": symbol, "interval": "1m", "startTime": start_ms,
        "endTime": end_ms, "limit": 1000,
    })
    request = urllib.request.Request(
        BINANCE_BASE + "/klines?" + query,
        headers={"Accept": "application/json", "User-Agent": "AI-Crypto-Hunter/2.0"},
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        rows = json.loads(response.read().decode("utf-8"))
    return [{
        "time": int(row[0]), "high": float(row[2]), "low": float(row[3]),
        "close": float(row[4]), "close_time": int(row[6]),
    } for row in rows]


def _judge_zone(zone, candles, horizon_minutes):
    cutoff = candles[0]["time"] + horizon_minutes * 60_000 if candles else 0
    window = [c for c in candles if c["time"] < cutoff]
    touch_index = None
    lower, upper = float(zone["lower"]), float(zone["upper"])
    side = zone.get("side")
    for index, candle in enumerate(window):
        if candle["low"] <= upper and candle["high"] >= lower:
            touch_index = index
            break
    if touch_index is None:
        return {"status": "not_touched", "touched": False}

    # A reaction is counted only if the favorable move reaches 0.25% beyond
    # the zone before price invalidates the zone by 0.25%. Same-candle hits
    # are ambiguous because 1m OHLC cannot reveal intrabar ordering.
    if side == "BID":
        favorable, adverse = upper * 1.0025, lower * 0.9975
    elif side == "ASK":
        favorable, adverse = lower * 0.9975, upper * 1.0025
    else:
        return {"status": "unknown_side", "touched": True}

    for candle in window[touch_index + 1:]:
        if side == "BID":
            hit_good, hit_bad = candle["high"] >= favorable, candle["low"] <= adverse
        else:
            hit_good, hit_bad = candle["low"] <= favorable, candle["high"] >= adverse
        if hit_good and hit_bad:
            return {"status": "ambiguous", "touched": True}
        if hit_good:
            return {"status": "success", "touched": True}
        if hit_bad:
            return {"status": "failure", "touched": True}
    return {"status": "neutral", "touched": True}


def evaluate_pending(limit=40):
    """Evaluate observations after 30 minutes of forward market data exist."""
    now_ms = int(time.time() * 1000)
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT id, observed_at, symbol, zones
                FROM liquidity_observations
                WHERE evaluated_at IS NULL
                  AND observed_at <= NOW() - INTERVAL '31 minutes'
                ORDER BY observed_at ASC
                LIMIT %s
            """, (int(limit),))
            pending = cur.fetchall()

    evaluated = 0
    for row_id, observed_at, symbol, zones in pending:
        start_ms = int(observed_at.timestamp() * 1000)
        end_ms = start_ms + 30 * 60_000
        try:
            candles = _fetch_forward_candles(symbol, start_ms, end_ms)
            results = {}
            for horizon in HORIZONS_MINUTES:
                results[str(horizon)] = [
                    _judge_zone(zone, candles, horizon) for zone in zones
                ]
            with _connect() as conn:
                with conn.cursor() as cur:
                    cur.execute("""
                        UPDATE liquidity_observations
                        SET evaluations = %s::jsonb, evaluated_at = NOW()
                        WHERE id = %s AND evaluated_at IS NULL
                    """, (json.dumps(results), row_id))
                conn.commit()
            evaluated += 1
        except Exception:
            # Leave the row pending so a transient Binance/database issue can retry.
            continue
    return evaluated


def history_report(symbol=None):
    """Return sample coverage and touched-zone reaction accuracy by horizon."""
    params = []
    where = ""
    if symbol:
        where = "WHERE symbol = %s"
        params.append(str(symbol).upper())
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT COUNT(*), COUNT(evaluated_at), MIN(observed_at), MAX(observed_at) "
                f"FROM liquidity_observations {where}", params
            )
            total, evaluated, first_seen, last_seen = cur.fetchone()
            cur.execute(
                f"SELECT evaluations FROM liquidity_observations "
                f"{where + ' AND' if where else 'WHERE'} evaluations IS NOT NULL "
                f"ORDER BY observed_at DESC LIMIT 10000", params
            )
            rows = cur.fetchall()

    report = {
        "database_configured": True, "samples": int(total or 0),
        "evaluated_samples": int(evaluated or 0),
        "first_sample": first_seen.isoformat() if first_seen else None,
        "last_sample": last_seen.isoformat() if last_seen else None,
        "horizons": {},
        "method": "1m Binance Spot candles; zone touch then +0.25% favorable move before -0.25% invalidation",
    }
    aggregate = {
        str(h): {"zones": 0, "touched": 0, "success": 0, "failure": 0,
                 "neutral": 0, "ambiguous": 0, "not_touched": 0}
        for h in HORIZONS_MINUTES
    }
    for (evaluations,) in rows:
        for horizon in HORIZONS_MINUTES:
            for item in (evaluations or {}).get(str(horizon), []):
                bucket = aggregate[str(horizon)]
                bucket["zones"] += 1
                status = item.get("status", "unknown")
                if status in bucket:
                    bucket[status] += 1
                if item.get("touched"):
                    bucket["touched"] += 1
    for horizon, bucket in aggregate.items():
        decisive = bucket["success"] + bucket["failure"]
        bucket["touch_rate_pct"] = round(100 * bucket["touched"] / bucket["zones"], 2) if bucket["zones"] else None
        bucket["reaction_accuracy_pct"] = round(100 * bucket["success"] / decisive, 2) if decisive else None
        bucket["decisive_cases"] = decisive
        report["horizons"][horizon] = bucket
    return report
