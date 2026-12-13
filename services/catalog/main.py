import logging
import os
import socket
import uuid
from contextlib import asynccontextmanager
import boto3
from botocore.config import Config
from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from psycopg.types.json import Json
from pydantic import BaseModel, Field
from common import db, directory
from common.auth import current_user, require_admin, require_seller

SCHEMA = """
CREATE TABLE IF NOT EXISTS products(
  id SERIAL PRIMARY KEY, title TEXT NOT NULL, price NUMERIC(12,2) NOT NULL,
  stock INT NOT NULL CHECK (stock >= 0));
CREATE TABLE IF NOT EXISTS product_images(
  key TEXT PRIMARY KEY, product_id INT NOT NULL REFERENCES products(id),
  status TEXT NOT NULL DEFAULT 'pending', scores JSONB, created_at TIMESTAMPTZ DEFAULT now());
ALTER TABLE products ADD COLUMN IF NOT EXISTS category TEXT NOT NULL DEFAULT 'Другое';
ALTER TABLE products ADD COLUMN IF NOT EXISTS description TEXT NOT NULL DEFAULT '';
ALTER TABLE products ADD COLUMN IF NOT EXISTS seller TEXT NOT NULL DEFAULT 'OneMart';
ALTER TABLE products ADD COLUMN IF NOT EXISTS seller_id INT;
ALTER TABLE products ADD COLUMN IF NOT EXISTS brand TEXT NOT NULL DEFAULT '';
ALTER TABLE products ADD COLUMN IF NOT EXISTS old_price NUMERIC(12,2);
ALTER TABLE products ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ;
ALTER TABLE products ADD COLUMN IF NOT EXISTS options JSON NOT NULL DEFAULT '{}';
UPDATE products SET category='Для дома' WHERE category='Дом';
"""

@asynccontextmanager
async def lifespan(_):
    db.init(SCHEMA)
    yield

app = FastAPI(title="catalog-service", lifespan=lifespan)

def s3():
    return boto3.client("s3", endpoint_url="https://storage.yandexcloud.net",
                        region_name="ru-central1", config=Config(signature_version="s3v4"))

class Product(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    price: float = Field(gt=0)
    stock: int = Field(ge=0)
    category: str = Field(default="Другое", max_length=60)
    description: str = Field(default="", max_length=2000)
    brand: str = Field(default="", max_length=80)
    old_price: float | None = Field(default=None, gt=0)
    options: dict[str, list[str]] = Field(default_factory=dict)

    def clean_options(self) -> dict:
        out = {}
        for k, v in list(self.options.items())[:6]:
            vals = []
            for x in v:
                x = x.strip()[:40]
                if x and x not in vals:
                    vals.append(x)
            if k.strip() and vals:
                out[k.strip()[:30]] = vals[:40]
        return out

class Reserve(BaseModel):
    quantity: int = Field(gt=0)

class Decision(BaseModel):
    key: str
    decision: str = Field(pattern="^(approve|reject)$")

@app.get("/products/ui", response_class=HTMLResponse)
def ui():
    with open(os.path.join(os.path.dirname(__file__), "ui.html"), encoding="utf-8") as f:
        return f.read()

STATIC = os.path.join(os.path.dirname(__file__), "static")
ALLOWED_STATIC = {"manifest.webmanifest": "application/manifest+json", "sw.js": "application/javascript",
                  "icon-192.png": "image/png", "icon-512.png": "image/png", "apple-touch-icon.png": "image/png"}

@app.get("/products/static/{name}")
def static_file(name: str):
    if name not in ALLOWED_STATIC:
        raise HTTPException(404, "not found")
    return FileResponse(os.path.join(STATIC, name), media_type=ALLOWED_STATIC[name],
                        headers={"Service-Worker-Allowed": "/products/", "Cache-Control": "no-cache"})

@app.get("/healthz")
def health():
    return {"ok": True}

@app.get("/readyz")
def ready():
    db.ping()
    return {"ok": True}

@app.post("/products", status_code=201)
def create(p: Product, user: dict = Depends(current_user)):
    require_seller(user)
    old = p.old_price if p.old_price and p.old_price > p.price else None
    info = directory.user_info(user["sub"]) or {}
    shop = info.get("shop_name") or user["name"]
    with db.connect() as c:
        return c.execute(
            "INSERT INTO products(title,price,stock,category,description,seller,seller_id,brand,old_price,options) "
            "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
            (p.title, p.price, p.stock, p.category, p.description, shop, user["sub"], p.brand, old,
             Json(p.clean_options()))).fetchone()

@app.get("/products/mine")
def mine(user: dict = Depends(current_user)):
    with db.connect() as c:
        return c.execute("SELECT * FROM products WHERE seller_id=%s AND deleted_at IS NULL ORDER BY id DESC",
                         (user["sub"],)).fetchall()

@app.delete("/products/{pid}")
def delete_product(pid: int, user: dict = Depends(current_user)):
    with db.connect() as c:
        row = c.execute("SELECT seller_id FROM products WHERE id=%s AND deleted_at IS NULL", (pid,)).fetchone()
        if not row:
            raise HTTPException(404, "product not found")
        if row["seller_id"] != user["sub"]:
            raise HTTPException(403, "this is not your product")
        keys = [r["key"] for r in c.execute("SELECT key FROM product_images WHERE product_id=%s", (pid,)).fetchall()]
        c.execute("UPDATE products SET deleted_at=now(), stock=0 WHERE id=%s", (pid,))
        c.execute("DELETE FROM product_images WHERE product_id=%s", (pid,))
    for key in keys:
        for bucket in (os.environ["RAW_BUCKET"], os.environ["PROCESSED_BUCKET"]):
            try:
                s3().delete_object(Bucket=bucket, Key=key)
            except Exception as e:  # noqa: BLE001
                logging.warning("could not delete %s from %s: %s", key, bucket, e)
    logging.info("product %s deleted by user %s", pid, user["sub"])
    return {"deleted": pid}

@app.get("/products/meta/whoami")
def whoami():
    return {"service": "catalog", "pod": socket.gethostname()}

@app.get("/products/moderation/queue", dependencies=[Depends(require_admin)])
def queue():
    with db.connect() as c:
        rows = c.execute("""SELECT i.key, i.scores, i.created_at, p.id AS product_id, p.title
                            FROM product_images i JOIN products p ON p.id=i.product_id
                            WHERE i.status='manual_review' ORDER BY i.created_at LIMIT 50""").fetchall()
    for r in rows:
        r["url"] = s3().generate_presigned_url("get_object", ExpiresIn=600, Params={
            "Bucket": os.environ["RAW_BUCKET"], "Key": r["key"]})
    return rows

@app.post("/products/moderation/decide", dependencies=[Depends(require_admin)])
def decide(d: Decision):
    with db.connect() as c:
        row = c.execute("SELECT status FROM product_images WHERE key=%s", (d.key,)).fetchone()
        if not row:
            raise HTTPException(404, "image not found")
        if d.decision == "approve":
            s3().copy_object(Bucket=os.environ["PROCESSED_BUCKET"], Key=d.key,
                             CopySource={"Bucket": os.environ["RAW_BUCKET"], "Key": d.key})
        status = "approved" if d.decision == "approve" else "rejected"
        c.execute("UPDATE product_images SET status=%s WHERE key=%s", (status, d.key))
    return {"key": d.key, "status": status}

@app.get("/products")
def products():
    with db.connect() as c:
        return c.execute("SELECT * FROM products WHERE deleted_at IS NULL ORDER BY id DESC LIMIT 200").fetchall()

@app.post("/products/{pid}/images")
def upload_url(pid: int, user: dict = Depends(current_user)):
    key = f"products/{pid}/{uuid.uuid4()}.jpg"
    with db.connect() as c:
        row = c.execute("SELECT seller_id FROM products WHERE id=%s AND deleted_at IS NULL", (pid,)).fetchone()
        if not row:
            raise HTTPException(404, "product not found")
        if row["seller_id"] != user["sub"]:
            raise HTTPException(403, "this is not your product")
        c.execute("INSERT INTO product_images(key,product_id) VALUES(%s,%s)", (key, pid))
    url = s3().generate_presigned_url("put_object", ExpiresIn=600, Params={
        "Bucket": os.environ["RAW_BUCKET"], "Key": key, "ContentType": "image/jpeg"})
    return {"key": key, "upload_url": url}

@app.get("/products/{pid}/images")
def images(pid: int):
    with db.connect() as c:
        rows = c.execute("SELECT key,status,scores FROM product_images WHERE product_id=%s", (pid,)).fetchall()
    for r in rows:
        if r["status"] == "approved":
            r["url"] = s3().generate_presigned_url("get_object", ExpiresIn=600, Params={
                "Bucket": os.environ["PROCESSED_BUCKET"], "Key": r["key"]})
    return rows

@app.post("/internal/products/{pid}/reserve")
def reserve(pid: int, body: Reserve):
    with db.connect() as c:
        row = c.execute("UPDATE products SET stock=stock-%s WHERE id=%s AND stock>=%s AND deleted_at IS NULL "
                        "RETURNING price, title, seller_id", (body.quantity, pid, body.quantity)).fetchone()
    if not row:
        raise HTTPException(409, "not enough stock or no such product")
    return row

@app.get("/internal/products/{pid}")
def internal_info(pid: int):
    with db.connect() as c:
        row = c.execute("SELECT id,title,seller_id,seller FROM products WHERE id=%s AND deleted_at IS NULL",
                        (pid,)).fetchone()
    if not row:
        raise HTTPException(404, "product not found")
    return row
