"""Database connection and storage helpers."""
import os
import sqlite3
from typing import Optional

def get_db_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    """Returns a SQLite connection for local development and testing."""
    target_path = db_path or os.getenv("DB_PATH", "./data/kpi_metrics.db")
    os.makedirs(os.path.dirname(os.path.abspath(target_path)), exist_ok=True)
    conn = sqlite3.connect(target_path)
    conn.row_factory = sqlite3.Row
    return conn
