"""
Live Data Ingestion Engine using Scrapling
Scrapes genuine operational & financial time-series datasets:
1. Global Web & API Traffic Telemetry (Wikimedia Observatory)
2. Financial & Transactional Telemetry (Live Exchange Klines)
"""

import math
import os
import json
import re
import sqlite3
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional
import pandas as pd
from scrapling import Fetcher
from ..config import config
from .db import get_db_connection

def init_tables(conn: sqlite3.Connection):
    """Initializes standard enterprise KPI schema."""
    cursor = conn.cursor()
    
    # 1. Aggregated KPI time-series stream for Detection Agent
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS kpi_stream (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        timestamp TEXT NOT NULL,
        metric_id TEXT NOT NULL,
        metric_name TEXT NOT NULL,
        domain TEXT NOT NULL,           -- 'web_traffic' or 'financial_market'
        kpi_value REAL NOT NULL,
        volume INTEGER NOT NULL,
        UNIQUE(timestamp, metric_id)
    );
    """)

    # 2. Granular dimensional event table for SQL Drill-Down Agent
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS kpi_raw_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        timestamp TEXT NOT NULL,
        metric_id TEXT NOT NULL,
        domain TEXT NOT NULL,
        kpi_value REAL NOT NULL,
        volume INTEGER NOT NULL,
        dimension_1_name TEXT,          -- e.g., 'region' or 'asset_symbol'
        dimension_1_value TEXT,
        dimension_2_name TEXT,          -- e.g., 'device_type' or 'category'
        dimension_2_value TEXT,
        dimension_3_name TEXT,          -- e.g., 'traffic_type' or 'quote_currency'
        dimension_3_value TEXT
    );
    """)

    # Indices for high-performance time-window and dimensional slicing
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_kpi_stream_ts ON kpi_stream(timestamp, metric_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_raw_events_ts ON kpi_raw_events(timestamp, metric_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_raw_events_dim1 ON kpi_raw_events(dimension_1_value);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_raw_events_dim2 ON kpi_raw_events(dimension_2_value);")
    
    conn.commit()


def _parse_wikimedia_hour(raw_ts: Any) -> Optional[str]:
    """Validates a Wikimedia YYYYMMDDHH timestamp and formats it as SQL UTC timestamp."""
    if not isinstance(raw_ts, str) or not re.fullmatch(r"\d{10}", raw_ts):
        return None
    try:
        dt = datetime.strptime(raw_ts, "%Y%m%d%H")
    except ValueError:
        return None
    return dt.strftime("%Y-%m-%d %H:00:00")


def _non_negative_finite_float(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num) or num < 0.0:
        return None
    return num


def _non_negative_int(value: Any) -> Optional[int]:
    if isinstance(value, bool) or value is None:
        return None
    try:
        num = int(value)
    except (TypeError, ValueError):
        return None
    if num < 0:
        return None
    return num


def scrape_web_traffic_telemetry(days_back: int = 14) -> List[Dict[str, Any]]:
    """
    Scrapes real hourly web traffic telemetry across global regions and device types using Scrapling.
    """
    if isinstance(days_back, bool) or not isinstance(days_back, int) or not (1 <= days_back <= 365):
        raise ValueError(f"days_back must be an integer in [1, 365], got {days_back!r}.")
    print("[Scrapling] Fetching live Global Web & API Traffic Telemetry...")
    records = []
    
    # Dimensions
    projects = {
        "en.wikipedia": "North_America_Global",
        "de.wikipedia": "Europe_Central",
        "ja.wikipedia": "Asia_Pacific",
        "es.wikipedia": "Latin_America_Spain",
        "fr.wikipedia": "Europe_West"
    }
    access_methods = ["desktop", "mobile-web", "mobile-app"]
    agents = ["user", "spider"]  # Human users vs bot/crawler traffic
    
    # Calculate timestamps (past N days)
    end_dt = datetime.now(timezone.utc)
    start_dt = end_dt - pd.Timedelta(days=days_back)
    start_str = start_dt.strftime("%Y%m%d00")
    end_str = end_dt.strftime("%Y%m%d00")

    for proj, region_label in projects.items():
        for access in access_methods:
            for agent in agents:
                url = f"https://wikimedia.org/api/rest_v1/metrics/pageviews/aggregate/{proj}/{access}/{agent}/hourly/{start_str}/{end_str}"
                try:
                    response = Fetcher.get(
                        url, timeout=12, follow_redirects=False, verify=True
                    )
                    if response.status == 200:
                        data = response.json()
                        items = data.get("items", []) if isinstance(data, dict) else []
                        for item in items:
                            if not isinstance(item, dict):
                                continue
                            dt_formatted = _parse_wikimedia_hour(item.get("timestamp"))
                            views = _non_negative_int(item.get("views", 0))
                            if dt_formatted is None or views is None:
                                continue

                            records.append({
                                "timestamp": dt_formatted,
                                "metric_id": "web_request_volume",
                                "metric_name": "Hourly Web Request Volume",
                                "domain": "web_traffic",
                                "kpi_value": float(views),
                                "volume": views,
                                "dim1_name": "region",
                                "dim1_val": region_label,
                                "dim2_name": "device_type",
                                "dim2_val": access,
                                "dim3_name": "traffic_type",
                                "dim3_val": agent
                            })
                except Exception as e:
                    print(f"Error fetching {proj}/{access}/{agent}: {e}")
                    
    print(f"[Scrapling] Harvested {len(records)} live web traffic dimensional records.")
    return records


def scrape_financial_telemetry(hours_back: int = 300) -> List[Dict[str, Any]]:
    """
    Scrapes live hourly financial trading volume and transaction counts using Scrapling.
    """
    if isinstance(hours_back, bool) or not isinstance(hours_back, int) or not (1 <= hours_back <= 1000):
        raise ValueError(f"hours_back must be an integer in [1, 1000], got {hours_back!r}.")
    print("[Scrapling] Fetching live Financial Transaction & Trading Telemetry...")
    records = []
    
    symbols_meta = {
        "BTCUSDT": {"symbol": "BTC", "category": "Store_of_Value", "quote": "USDT"},
        "ETHUSDT": {"symbol": "ETH", "category": "Smart_Contracts", "quote": "USDT"},
        "SOLUSDT": {"symbol": "SOL", "category": "High_Throughput_L1", "quote": "USDT"},
        "BNBUSDT": {"symbol": "BNB", "category": "Ecosystem_Utility", "quote": "USDT"},
        "DOGEUSDT": {"symbol": "DOGE", "category": "Community_Asset", "quote": "USDT"}
    }

    for pair, meta in symbols_meta.items():
        url = f"https://api.binance.com/api/v3/klines?symbol={pair}&interval=1h&limit={hours_back}"
        try:
            response = Fetcher.get(
                url, timeout=12, follow_redirects=False, verify=True
            )
            if response.status == 200:
                klines = response.json()
                if not isinstance(klines, list):
                    continue
                for k in klines:
                    if not isinstance(k, (list, tuple)) or len(k) < 9:
                        continue
                    open_time_ms = _non_negative_finite_float(k[0])
                    volume = _non_negative_finite_float(k[5])
                    quote_volume = _non_negative_finite_float(k[7])
                    trade_count = _non_negative_int(k[8])
                    if (
                        open_time_ms is None
                        or open_time_ms <= 0.0
                        or volume is None
                        or quote_volume is None
                        or trade_count is None
                    ):
                        continue
                    try:
                        dt = datetime.fromtimestamp(open_time_ms / 1000.0, tz=timezone.utc)
                    except (OverflowError, OSError, ValueError):
                        continue
                    dt_str = dt.strftime("%Y-%m-%d %H:%M:%S")

                    records.append({
                        "timestamp": dt_str,
                        "metric_id": "financial_trade_volume",
                        "metric_name": "Hourly Trade Execution Volume",
                        "domain": "financial_market",
                        "kpi_value": quote_volume,
                        "volume": trade_count,
                        "dim1_name": "asset_symbol",
                        "dim1_val": meta["symbol"],
                        "dim2_name": "asset_category",
                        "dim2_val": meta["category"],
                        "dim3_name": "quote_currency",
                        "dim3_val": meta["quote"]
                    })
        except Exception as e:
            print(f"Error fetching financial pair {pair}: {e}")

    print(f"[Scrapling] Harvested {len(records)} live financial dimensional records.")
    return records


def ingest_live_data(db_path: Optional[str] = None):
    """
    Orchestrates the live scraping and ingestion of both web traffic and financial telemetry.
    """
    conn = get_db_connection(db_path)
    init_tables(conn)
    cursor = conn.cursor()

    # 1. Scrape data
    web_records = scrape_web_traffic_telemetry(days_back=7)
    fin_records = scrape_financial_telemetry(hours_back=168)  # 7 days of hourly data

    all_raw = web_records + fin_records
    print(f"Total live records to store: {len(all_raw)}")

    # 2. Batch insert into kpi_raw_events
    raw_tuples = [
        (
            r["timestamp"], r["metric_id"], r["domain"], r["kpi_value"], r["volume"],
            r["dim1_name"], r["dim1_val"], r["dim2_name"], r["dim2_val"], r["dim3_name"], r["dim3_val"]
        )
        for r in all_raw
    ]
    cursor.executemany("""
    INSERT INTO kpi_raw_events (
        timestamp, metric_id, domain, kpi_value, volume,
        dimension_1_name, dimension_1_value,
        dimension_2_name, dimension_2_value,
        dimension_3_name, dimension_3_value
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
    """, raw_tuples)

    # 3. Aggregate into kpi_stream (total hourly metric rollups)
    cursor.execute("""
    INSERT OR REPLACE INTO kpi_stream (timestamp, metric_id, metric_name, domain, kpi_value, volume)
    SELECT 
        timestamp,
        metric_id,
        CASE 
            WHEN domain = 'web_traffic' THEN 'Global Web Traffic Requests'
            ELSE 'Global Financial Transaction Volume'
        END AS metric_name,
        domain,
        SUM(kpi_value) AS kpi_value,
        SUM(volume) AS volume
    FROM kpi_raw_events
    GROUP BY timestamp, metric_id, domain;
    """)

    conn.commit()
    
    # Query summary counts
    cursor.execute("SELECT metric_id, count(*), min(timestamp), max(timestamp) FROM kpi_stream GROUP BY metric_id;")
    stream_summary = cursor.fetchall()
    print("\n--- KPI Stream Ingestion Summary ---")
    for row in stream_summary:
        print(f"Metric: {row[0]} | Points: {row[1]} | From: {row[2]} To: {row[3]}")

    conn.close()
    print("Live data ingestion completed successfully!")

if __name__ == "__main__":
    ingest_live_data()
