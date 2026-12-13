import logging
import os
import socket
from contextlib import asynccontextmanager
import httpx
import psycopg
from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field
from common import db, directory, mailer
from common.auth import current_user

CATALOG_URL = os.environ.get("CATALOG_URL", "http://catalog")
ORDER_URL = os.environ.get("ORDER_URL", "http://order")

SCHEMA = """
CREATE TABLE IF NOT EXISTS reviews(
  id SERIAL PRIMARY KEY, product_id INT NOT NULL, author TEXT NOT NULL,
  rating INT NOT NULL CHECK (rating BETWEEN 1 AND 5), text TEXT,
  created_at TIMESTAMPTZ DEFAULT now());
ALTER TABLE reviews ADD COLUMN IF NOT EXISTS user_id INT;
CREATE UNIQUE INDEX IF NOT EXISTS reviews_one_per_user ON reviews(product_id, user_id) WHERE user_id IS NOT NULL;
CREATE TABLE IF NOT EXISTS messages(
  id SERIAL PRIMARY KEY, product_id INT NOT NULL, product_title TEXT NOT NULL,
  seller_id INT NOT NULL, seller_name TEXT NOT NULL, buyer_id INT NOT NULL, buyer_name TEXT NOT NULL,
  sender_id INT NOT NULL, text TEXT NOT NULL, created_at TIMESTAMPTZ DEFAULT now());
CREATE INDEX IF NOT EXISTS messages_thread ON messages(product_id, buyer_id, id);
"""

@asynccontextmanager
async def lifespan(_):
    db.init(SCHEMA)
    yield

app = FastAPI(title="review-service", lifespan=lifespan)

class Review(BaseModel):
    product_id: int
    rating: int = Field(ge=1, le=5)
    text: str = Field(default="", max_length=2000)

class Msg(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    buyer_id: int | None = None

def catalog_product(pid: int) -> dict:
    try:
        r = httpx.get(f"{CATALOG_URL}/internal/products/{pid}", timeout=5)
    except httpx.HTTPError:
        raise HTTPException(503, "catalog unavailable")
    if r.status_code == 404:
        raise HTTPException(404, "product not found")
    r.raise_for_status()
    return r.json()

def has_bought(uid: int, pid: int) -> bool:
    try:
        r = httpx.get(f"{ORDER_URL}/internal/orders/purchased", params={"user_id": uid, "product_id": pid}, timeout=5)
        r.raise_for_status()
    except httpx.HTTPError:
        logging.error("order service unavailable")
        raise HTTPException(503, "order service unavailable")
    return bool(r.json()["purchased"])

@app.get("/healthz")
def health():
    return {"ok": True}

@app.get("/readyz")
def ready():
    db.ping()
    return {"ok": True}

@app.get("/reviews/meta/whoami")
def whoami():
    return {"service": "review", "pod": socket.gethostname()}

# ---------- отзывы: только покупатель и только один раз ----------
@app.get("/reviews/can")
def can_review(product_id: int, user: dict = Depends(current_user)):
    with db.connect() as c:
        done = c.execute("SELECT 1 FROM reviews WHERE product_id=%s AND user_id=%s", (product_id, user["sub"])).fetchone()
    if done:
        return {"can": False, "reason": "already"}
    if not has_bought(user["sub"], product_id):
        return {"can": False, "reason": "not_buyer"}
    return {"can": True, "reason": None}

@app.post("/reviews", status_code=201)
def create(r: Review, user: dict = Depends(current_user)):
    if not has_bought(user["sub"], r.product_id):
        raise HTTPException(403, "оставить отзыв может только покупатель этого товара")
    try:
        with db.connect() as c:
            return c.execute("INSERT INTO reviews(product_id,author,rating,text,user_id) VALUES(%s,%s,%s,%s,%s) RETURNING *",
                             (r.product_id, user["name"], r.rating, r.text, user["sub"])).fetchone()
    except psycopg.errors.UniqueViolation:
        raise HTTPException(409, "вы уже оставили отзыв на этот товар")

@app.get("/reviews")
def list_reviews(product_id: int):
    with db.connect() as c:
        return c.execute("SELECT id,product_id,author,rating,text,created_at FROM reviews WHERE product_id=%s "
                         "ORDER BY id DESC LIMIT 50", (product_id,)).fetchall()

# ---------- чат покупатель ↔ продавец (поток = товар + покупатель) ----------
@app.get("/reviews/chat/inbox")
def inbox(user: dict = Depends(current_user)):
    with db.connect() as c:
        rows = c.execute("SELECT DISTINCT ON (product_id, buyer_id) id, product_id, product_title, buyer_id, buyer_name, "
                         "seller_id, seller_name, sender_id, text, created_at FROM messages "
                         "WHERE buyer_id=%s OR seller_id=%s ORDER BY product_id, buyer_id, id DESC",
                         (user["sub"], user["sub"])).fetchall()
    return sorted(rows, key=lambda r: r["id"], reverse=True)

@app.get("/reviews/chat/{pid}")
def thread(pid: int, buyer_id: int | None = None, user: dict = Depends(current_user)):
    bid = buyer_id or user["sub"]
    with db.connect() as c:
        rows = c.execute("SELECT id,product_title,seller_id,seller_name,buyer_id,buyer_name,sender_id,text,created_at "
                         "FROM messages WHERE product_id=%s AND buyer_id=%s ORDER BY id LIMIT 300", (pid, bid)).fetchall()
    if rows and user["sub"] not in (rows[0]["buyer_id"], rows[0]["seller_id"]):
        raise HTTPException(403, "this conversation is not yours")
    if not rows and bid != user["sub"]:
        raise HTTPException(403, "this conversation is not yours")
    meta = None
    if rows:
        f = rows[0]
        meta = {"product_title": f["product_title"], "seller_id": f["seller_id"], "seller_name": f["seller_name"],
                "buyer_id": f["buyer_id"], "buyer_name": f["buyer_name"]}
    return {"meta": meta, "messages": [{"id": r["id"], "sender_id": r["sender_id"], "text": r["text"],
                                        "created_at": r["created_at"]} for r in rows]}

@app.post("/reviews/chat/{pid}", status_code=201)
def send(pid: int, m: Msg, user: dict = Depends(current_user)):
    p = catalog_product(pid)
    if p["seller_id"] is None:
        raise HTTPException(400, "у этого товара нет продавца для чата")
    uid = user["sub"]
    if uid == p["seller_id"]:
        if not m.buyer_id:
            raise HTTPException(422, "buyer_id is required for the seller")
        with db.connect() as c:
            t = c.execute("SELECT buyer_name FROM messages WHERE product_id=%s AND buyer_id=%s AND seller_id=%s LIMIT 1",
                          (pid, m.buyer_id, uid)).fetchone()
        if not t:
            raise HTTPException(403, "seller cannot start a conversation")
        buyer_id, buyer_name, recipient = m.buyer_id, t["buyer_name"], m.buyer_id
    else:
        buyer_id, buyer_name, recipient = uid, user["name"], p["seller_id"]
    with db.connect() as c:
        row = c.execute("INSERT INTO messages(product_id,product_title,seller_id,seller_name,buyer_id,buyer_name,sender_id,text) "
                        "VALUES(%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id,sender_id,text,created_at",
                        (pid, p["title"], p["seller_id"], p["seller"], buyer_id, buyer_name, uid, m.text)).fetchone()
    info = directory.user_info(recipient)
    if info and info.get("email"):
        mailer.send(info["email"], f"OneMart: новое сообщение по товару «{p['title']}»",
                    f"Здравствуйте, {info['name']}!\n\n{user['name']} написал(а) вам по товару «{p['title']}»:\n\n"
                    f"{m.text}\n\nОтветьте в разделе «Сообщения» на OneMart.")
    return row
