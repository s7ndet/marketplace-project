import json
import logging
import os
import sys
import psycopg
from psycopg.rows import dict_row

class JsonFormatter(logging.Formatter):
    def format(self, r):
        return json.dumps({"level": r.levelname, "msg": r.getMessage(), "logger": r.name}, ensure_ascii=False)

h = logging.StreamHandler(sys.stdout)
h.setFormatter(JsonFormatter())
logging.basicConfig(level=logging.INFO, handlers=[h])

def connect():
    return psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row)

def init(schema: str):
    with connect() as c:
        c.execute("SELECT pg_advisory_xact_lock(7)")
        c.execute(schema)

def ping():
    with connect() as c:
        c.execute("SELECT 1")
