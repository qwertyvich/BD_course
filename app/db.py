from pathlib import Path
import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]


def connect(dbname=None):
    return psycopg.connect(dbname=dbname, row_factory=dict_row)


def query_file(name):
    return (ROOT / "sql" / "queries" / (name + ".sql")).read_text()
