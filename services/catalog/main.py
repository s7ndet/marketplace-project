import os
import uuid
from contextlib import asynccontextmanager
import boto3
from botocore.config import Config
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from common import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS products(
  id SERIAL PRIMARY KEY, title TEXT NOT NULL, price NUMERIC(12,2) NOT NULL,
  stock INT NOT NULL CHECK (stock >= 0));
CREATE TABLE IF NOT EXISTS product_images(
  key TEXT PRIMARY KEY, product_id INT NOT NULL REFERENCES products(id),
  status TEXT NOT NULL DEFAULT 'pending', scores JSONB, created_at TIMESTAMPTZ DEFAULT now());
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

class Reserve(BaseModel):
    quantity: int = Field(gt=0)

@app.get("/healthz")
def health():
    return {"ok": True}

@app.get("/readyz")
def ready():
    db.ping()
    return {"ok": True}

@app.post("/products", status_code=201)
def create(p: Product):
    with db.connect() as c:
        return c.execute("INSERT INTO products(title,price,stock) VALUES(%s,%s,%s) RETURNING *",
                         (p.title, p.price, p.stock)).fetchone()

@app.get("/products")
def products():
    with db.connect() as c:
        return c.execute("SELECT * FROM products ORDER BY id DESC LIMIT 50").fetchall()

@app.post("/products/{pid}/images")
def upload_url(pid: int):
    key = f"products/{pid}/{uuid.uuid4()}.jpg"
    with db.connect() as c:
        if not c.execute("SELECT 1 FROM products WHERE id=%s", (pid,)).fetchone():
            raise HTTPException(404, "product not found")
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
        row = c.execute("UPDATE products SET stock=stock-%s WHERE id=%s AND stock>=%s RETURNING price",
                        (body.quantity, pid, body.quantity)).fetchone()
    if not row:
        raise HTTPException(409, "not enough stock or no such product")
    return row
