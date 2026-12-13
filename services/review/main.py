from contextlib import asynccontextmanager
from fastapi import FastAPI
from pydantic import BaseModel, Field
from common import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS reviews(
  id SERIAL PRIMARY KEY, product_id INT NOT NULL, author TEXT NOT NULL,
  rating INT NOT NULL CHECK (rating BETWEEN 1 AND 5), text TEXT,
  created_at TIMESTAMPTZ DEFAULT now());
"""

@asynccontextmanager
async def lifespan(_):
    db.init(SCHEMA)
    yield

app = FastAPI(title="review-service", lifespan=lifespan)

class Review(BaseModel):
    product_id: int
    author: str = Field(min_length=1)
    rating: int = Field(ge=1, le=5)
    text: str = Field(default="", max_length=2000)

@app.get("/healthz")
def health():
    return {"ok": True}

@app.get("/readyz")
def ready():
    db.ping()
    return {"ok": True}

@app.post("/reviews", status_code=201)
def create(r: Review):
    with db.connect() as c:
        return c.execute("INSERT INTO reviews(product_id,author,rating,text) VALUES(%s,%s,%s,%s) RETURNING *",
                         (r.product_id, r.author, r.rating, r.text)).fetchone()

@app.get("/reviews")
def list_reviews(product_id: int):
    with db.connect() as c:
        return c.execute("SELECT * FROM reviews WHERE product_id=%s ORDER BY id DESC LIMIT 50", (product_id,)).fetchall()
