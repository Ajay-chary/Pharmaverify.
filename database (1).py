"""All SQL lives here."""
import sqlite3
from contextlib import closing
from pathlib import Path
import pandas as pd

DATA = Path(__file__).parent / "data"
DB = DATA / "pharmaverify.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS products(id INTEGER PRIMARY KEY, code TEXT NOT NULL UNIQUE,
 name TEXT NOT NULL, strength TEXT, dosage_form TEXT);
CREATE TABLE IF NOT EXISTS batches(id INTEGER PRIMARY KEY,
 product_id INTEGER NOT NULL REFERENCES products(id), batch_no TEXT NOT NULL,
 mfg_date TEXT NOT NULL, exp_date TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP,
 UNIQUE(product_id, batch_no));
CREATE TABLE IF NOT EXISTS inspections(id INTEGER PRIMARY KEY,
 batch_id INTEGER NOT NULL REFERENCES batches(id), level TEXT, inspector TEXT, result TEXT,
 defect TEXT, severity TEXT, notes TEXT, photo TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS criteria(id INTEGER PRIMARY KEY, test_type TEXT, material TEXT,
 min_value REAL, max_value REAL, unit TEXT, spec_ref TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tests(id INTEGER PRIMARY KEY,
 batch_id INTEGER NOT NULL REFERENCES batches(id), criteria_id INTEGER REFERENCES criteria(id),
 test_type TEXT, value REAL, unit TEXT, result TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS issues(id INTEGER PRIMARY KEY,
 batch_id INTEGER NOT NULL REFERENCES batches(id), source TEXT, code TEXT, reason TEXT,
 created_at TEXT DEFAULT CURRENT_TIMESTAMP);
"""

def connect():
    DATA.mkdir(exist_ok=True)
    con = sqlite3.connect(DB)
    con.execute("PRAGMA foreign_keys = ON")
    return con

def init():
    with closing(connect()) as con:
        con.executescript(SCHEMA)

def run(sql, params=()):
    """Run one change (INSERT, DELETE) and save it."""
    with closing(connect()) as con, con:
        return con.execute(sql, params).lastrowid

def table(sql, params=()):
    """Run a SELECT and return a pandas table."""
    with closing(connect()) as con:
        return pd.read_sql_query(sql, con, params=params)

def batches():
    return table("""SELECT b.id, p.name AS product, p.code, b.batch_no, b.mfg_date, b.exp_date
                    FROM batches b JOIN products p ON p.id = b.product_id ORDER BY b.id DESC""")

def save_issues(batch_id, source, issues):
    """Replace the old issues from this check with the new ones."""
    run("DELETE FROM issues WHERE batch_id=? AND source=?", (batch_id, source))
    for code, reason in issues:
        run("INSERT INTO issues(batch_id, source, code, reason) VALUES(?,?,?,?)",
            (batch_id, source, code, reason))
