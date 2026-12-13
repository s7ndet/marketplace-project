import logging
import os
from contextlib import asynccontextmanager
import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from common import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS orders(
  id SERIAL PRIMARY KEY, buyer TEXT NOT NULL, product_id INT NOT NULL,
  quantity INT NOT NULL, total NUMERIC(12,2) NOT NULL,
  status TEXT NOT NULL DEFAULT 'created', created_at TIMESTAMPTZ DEFAULT now());
"""

@asynccontextmanager
async def lifespan(_):
    db.init(SCHEMA)
    yield

app = FastAPI(title="order-service", lifespan=lifespan)

class Order(BaseModel):
    buyer: str = Field(min_length=1)
    product_id: int
    quantity: int = Field(gt=0)

@app.get("/healthz")
def health():
    return {"ok": True}

@app.get("/readyz")
def ready():
    db.ping()
    return {"ok": True}

@app.post("/orders", status_code=201)
def create(o: Order):
    try:
        r = httpx.post(f"{os.environ['CATALOG_URL']}/internal/products/{o.product_id}/reserve",
                       json={"quantity": o.quantity}, timeout=5)
    except httpx.HTTPError:
        logging.error("catalog unavailable")
        raise HTTPException(503, "catalog unavailable")
    if r.status_code == 409:
        raise HTTPException(409, "not enough stock or no such product")
    r.raise_for_status()
    total = float(r.json()["price"]) * o.quantity
    with db.connect() as c:
        return c.execute("INSERT INTO orders(buyer,product_id,quantity,total) VALUES(%s,%s,%s,%s) RETURNING *",
                         (o.buyer, o.product_id, o.quantity, total)).fetchone()

@app.get("/orders/{oid}")
def get(oid: int):
    with db.connect() as c:
        row = c.execute("SELECT * FROM orders WHERE id=%s", (oid,)).fetchone()
    if not row:
        raise HTTPException(404, "not found")
    return row
