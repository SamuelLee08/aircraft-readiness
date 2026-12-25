"""Stage 3: build data/readiness.db from data/clean/*.csv, using sql/schema.sql as is.

Safe to re-run: the database is rebuilt from nothing each time. It is built in a
temporary local folder, checked, and only then put in place, so a failed load
leaves any existing database untouched. (SQLite is also unreliable on network folders.)
"""
import filecmp
import os
import shutil
import sqlite3
import tempfile
from pathlib import Path

from common import CLEAN_DIR, COLUMNS, DB_PATH, ROOT, SCHEMA_PATH, read_csv

INTEGER_COLUMNS = {"flight_id", "event_id", "request_id", "is_grounding", "quantity"}


def to_sql_value(column, text):
    """Blank means NULL (no value). Number columns become whole numbers."""
    if text == "":
        return None
    return int(text) if column in INTEGER_COLUMNS else text


def insert_table(conn, table):
    columns = COLUMNS[table]
    df = read_csv(CLEAN_DIR / f"{table}.csv")
    rows = [[to_sql_value(c, v) for c, v in zip(columns, row)]
            for row in df[columns].itertuples(index=False)]
    marks = ", ".join("?" for _ in columns)
    conn.executemany(f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({marks})", rows)
    return len(rows)


def build(path):
    """Create the tables and load every row in one transaction: all of it or none."""
    conn = sqlite3.connect(path, isolation_level=None)  # we write BEGIN and COMMIT ourselves
    try:
        # Must run before BEGIN: SQLite ignores this setting inside a transaction.
        conn.execute("PRAGMA foreign_keys = ON")
        if conn.execute("PRAGMA foreign_keys").fetchone() != (1,):
            raise RuntimeError("Foreign keys could not be switched on")
        conn.executescript("BEGIN;\n" + SCHEMA_PATH.read_text(encoding="utf-8"))
        for table in COLUMNS:  # parents first
            expected = insert_table(conn, table)
            actual = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            if actual != expected:
                raise RuntimeError(f"{table}: {expected} rows sent, {actual} stored")
            print(f"load:     {table:18} {actual:5} rows")
        conn.execute("COMMIT")
        check(conn)
    finally:
        conn.close()  # closing with an open transaction undoes it


def check(conn):
    orphans = conn.execute("PRAGMA foreign_key_check").fetchall()
    integrity = conn.execute("PRAGMA integrity_check").fetchall()
    print(f"load:     foreign_key_check: {len(orphans)} problems, integrity_check: {integrity[0][0]}")
    if orphans or integrity != [("ok",)]:
        raise RuntimeError(f"Database checks failed: {orphans} {integrity}")


def put_in_place(built):
    """Copy next to the target, confirm the copy, then swap it in with one rename."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    arriving = DB_PATH.with_suffix(".db.tmp")
    shutil.copyfile(built, arriving)
    if not filecmp.cmp(built, arriving, shallow=False):
        raise RuntimeError("The copied database differs from the one that was built")
    os.replace(arriving, DB_PATH)


def main():
    with tempfile.TemporaryDirectory() as folder:
        built = Path(folder) / "readiness.db"
        build(built)
        put_in_place(built)
    print(f"load:     wrote {DB_PATH.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
