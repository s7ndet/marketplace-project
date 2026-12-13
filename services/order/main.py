import logging
import os
import socket
from contextlib import asynccontextmanager
import httpx
import psycopg
from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field
from common import auth, db, directory, mailer, security
from common.auth import current_user, require_admin

FIRST_ORDER_DISCOUNT = 10
EMAIL_RE = r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id SERIAL PRIMARY KEY, name TEXT NOT NULL, login TEXT NOT NULL UNIQUE,
  pw_hash TEXT NOT NULL, created_at TIMESTAMPTZ DEFAULT now());
ALTER TABLE users ADD COLUMN IF NOT EXISTS email TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS phone TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS role TEXT NOT NULL DEFAULT 'buyer';
ALTER TABLE users ADD COLUMN IF NOT EXISTS shop_name TEXT;
UPDATE users SET email=login WHERE email IS NULL AND login LIKE '%@%';
UPDATE users SET phone=regexp_replace(login,'[^0-9]','','g') WHERE phone IS NULL AND login NOT LIKE '%@%';
CREATE UNIQUE INDEX IF NOT EXISTS users_email_uq ON users(lower(email)) WHERE email IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS users_phone_uq ON users(phone) WHERE phone IS NOT NULL;
CREATE TABLE IF NOT EXISTS orders(
  id SERIAL PRIMARY KEY, buyer TEXT NOT NULL, product_id INT NOT NULL,
  quantity INT NOT NULL, total NUMERIC(12,2) NOT NULL,
  status TEXT NOT NULL DEFAULT 'created', created_at TIMESTAMPTZ DEFAULT now());
ALTER TABLE orders ADD COLUMN IF NOT EXISTS user_id INT;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS address TEXT NOT NULL DEFAULT '';
ALTER TABLE orders ADD COLUMN IF NOT EXISTS delivery TEXT NOT NULL DEFAULT 'courier';
ALTER TABLE orders ADD COLUMN IF NOT EXISTS payment TEXT NOT NULL DEFAULT 'card';
ALTER TABLE orders ADD COLUMN IF NOT EXISTS title TEXT NOT NULL DEFAULT '';
ALTER TABLE orders ADD COLUMN IF NOT EXISTS discount_pct INT NOT NULL DEFAULT 0;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS checkout_id TEXT;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS variant TEXT NOT NULL DEFAULT '';
CREATE TABLE IF NOT EXISTS support_tickets(
  id SERIAL PRIMARY KEY, user_id INT NOT NULL, name TEXT NOT NULL, email TEXT,
  topic TEXT NOT NULL, message TEXT NOT NULL, order_id INT,
  status TEXT NOT NULL DEFAULT 'open', created_at TIMESTAMPTZ DEFAULT now());
"""

@asynccontextmanager
async def lifespan(_):
    db.init(SCHEMA)
    try:  # пользователи, у которых уже есть товары, становятся продавцами
        with db.connect() as c:
            c.execute("UPDATE users SET role='seller' WHERE role='buyer' AND id IN "
                      "(SELECT seller_id FROM products WHERE seller_id IS NOT NULL)")
    except Exception:  # noqa: BLE001
        logging.info("role migration skipped (no products table yet)")
    yield

app = FastAPI(title="order-service", lifespan=lifespan)

class Order(BaseModel):
    product_id: int
    quantity: int = Field(gt=0, le=100)
    address: str = Field(min_length=5, max_length=300)
    delivery: str = Field(default="courier", pattern="^(courier|pickup)$")
    payment: str = Field(default="card", pattern="^(card|cash)$")
    checkout_id: str = Field(min_length=8, max_length=64)
    variant: str = Field(default="", max_length=200)

class Register(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    email: str = Field(pattern=EMAIL_RE, max_length=120)
    phone: str = Field(default="", max_length=30)
    password: str = Field(min_length=6, max_length=100)
    role: str = Field(default="buyer", pattern="^(buyer|seller)$")
    shop_name: str = Field(default="", max_length=60)

class Profile(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    email: str = Field(pattern=EMAIL_RE, max_length=120)
    phone: str = Field(default="", max_length=30)
    shop_name: str = Field(default="", max_length=60)
    current_password: str = Field(default="", max_length=100)

class PasswordChange(BaseModel):
    old_password: str = Field(max_length=100)
    new_password: str = Field(min_length=6, max_length=100)

class Login(BaseModel):
    login: str
    password: str

class Ticket(BaseModel):
    topic: str = Field(pattern="^(order|payment|delivery|seller|other)$")
    message: str = Field(min_length=10, max_length=2000)
    order_id: int | None = None

@app.get("/healthz")
def health():
    return {"ok": True}

@app.get("/readyz")
def ready():
    db.ping()
    return {"ok": True}

@app.get("/orders/meta/whoami")
def whoami():
    return {"service": "order", "pod": socket.gethostname()}

# ---------- аккаунты (живут в order-service, маршрут /orders/auth/*) ----------
@app.post("/orders/auth/register", status_code=201)
def register(b: Register):
    email = b.email.strip().lower()
    phone = security.normalize_phone(b.phone) if b.phone.strip() else None
    if phone is not None and not 10 <= len(phone) <= 15:
        raise HTTPException(422, "некорректный номер телефона")
    try:
        with db.connect() as c:
            shop = (b.shop_name.strip() or b.name.strip()) if b.role == "seller" else None
            u = c.execute("INSERT INTO users(name,login,email,phone,pw_hash,role,shop_name) VALUES(%s,%s,%s,%s,%s,%s,%s) "
                          "RETURNING id,name,email,role,shop_name", (b.name.strip(), email, email, phone,
                                                                    security.hash_password(b.password), b.role, shop)).fetchone()
    except psycopg.errors.UniqueViolation:
        raise HTTPException(409, "этот email или телефон уже зарегистрирован")
    logging.info("user registered id=%s", u["id"])
    return {"token": auth.issue(u["id"], u["name"], u["role"]), "user": u}

@app.post("/orders/auth/login")
def login(b: Login):
    ident = b.login.strip()
    with db.connect() as c:
        if "@" in ident:
            u = c.execute("SELECT id,name,email,role,pw_hash FROM users WHERE email=%s OR login=%s",
                          (ident.lower(), ident.lower())).fetchone()
        else:
            u = c.execute("SELECT id,name,email,role,pw_hash FROM users WHERE phone=%s OR login=%s",
                          (security.normalize_phone(ident), ident.lower())).fetchone()
    if not u or not security.check_password(b.password, u["pw_hash"]):
        logging.warning("failed login attempt")
        raise HTTPException(401, "неверный email/телефон или пароль")
    return {"token": auth.issue(u["id"], u["name"], u["role"]),
            "user": {"id": u["id"], "name": u["name"], "email": u["email"], "role": u["role"]}}

@app.get("/orders/auth/me")
def me(user: dict = Depends(current_user)):
    info = directory.user_info(user["sub"]) or {}
    return {"id": user["sub"], "name": info.get("name", user["name"]), "email": info.get("email"),
            "phone": info.get("phone"), "role": info.get("role", "buyer"), "shop_name": info.get("shop_name")}

@app.put("/orders/auth/profile")
def update_profile(b: Profile, user: dict = Depends(current_user)):
    cur = directory.user_info(user["sub"])
    if not cur:
        raise HTTPException(404, "user not found")
    email = b.email.strip().lower()
    phone = security.normalize_phone(b.phone) if b.phone.strip() else None
    if phone is not None and not 10 <= len(phone) <= 15:
        raise HTTPException(422, "некорректный номер телефона")
    if email != (cur["email"] or "") or phone != cur["phone"]:
        with db.connect() as c:
            row = c.execute("SELECT pw_hash FROM users WHERE id=%s", (user["sub"],)).fetchone()
        if not security.check_password(b.current_password, row["pw_hash"]):
            raise HTTPException(403, "для смены email или телефона введите текущий пароль")
    shop = (b.shop_name.strip() or cur["name"]) if cur["role"] == "seller" else None
    try:
        with db.connect() as c:
            u = c.execute("UPDATE users SET name=%s,email=%s,login=%s,phone=%s,shop_name=%s WHERE id=%s "
                          "RETURNING id,name,email,phone,role,shop_name",
                          (b.name.strip(), email, email, phone, shop, user["sub"])).fetchone()
            if cur["role"] == "seller":
                try:
                    c.execute("UPDATE products SET seller=%s WHERE seller_id=%s", (shop, user["sub"]))
                except Exception:  # noqa: BLE001
                    logging.warning("could not rename seller on products")
    except psycopg.errors.UniqueViolation:
        raise HTTPException(409, "этот email или телефон уже занят")
    return {"token": auth.issue(u["id"], u["name"], u["role"]), "user": u}

@app.put("/orders/auth/password")
def change_password(b: PasswordChange, user: dict = Depends(current_user)):
    with db.connect() as c:
        row = c.execute("SELECT pw_hash FROM users WHERE id=%s", (user["sub"],)).fetchone()
        if not row or not security.check_password(b.old_password, row["pw_hash"]):
            raise HTTPException(403, "текущий пароль неверный")
        c.execute("UPDATE users SET pw_hash=%s WHERE id=%s", (security.hash_password(b.new_password), user["sub"]))
    return {"ok": True}

# ---------- заказы ----------
def has_prior_orders(uid: int, checkout_id: str | None = None) -> bool:
    with db.connect() as c:
        return c.execute("SELECT 1 FROM orders WHERE user_id=%s AND checkout_id IS DISTINCT FROM %s LIMIT 1",
                         (uid, checkout_id)).fetchone() is not None

@app.get("/orders/eligibility")
def eligibility(user: dict = Depends(current_user)):
    first = not has_prior_orders(user["sub"])
    return {"first_order": first, "discount_pct": FIRST_ORDER_DISCOUNT if first else 0}

@app.post("/orders", status_code=201)
def create(o: Order, user: dict = Depends(current_user)):
    if user.get("role") == "seller":
        raise HTTPException(403, "аккаунт продавца не может покупать — зарегистрируйте аккаунт покупателя")
    try:
        r = httpx.post(f"{os.environ['CATALOG_URL']}/internal/products/{o.product_id}/reserve",
                       json={"quantity": o.quantity}, timeout=5)
    except httpx.HTTPError:
        logging.error("catalog unavailable")
        raise HTTPException(503, "catalog unavailable")
    if r.status_code == 409:
        raise HTTPException(409, "not enough stock or no such product")
    r.raise_for_status()
    item = r.json()
    pct = 0 if has_prior_orders(user["sub"], o.checkout_id) else FIRST_ORDER_DISCOUNT
    total = round(float(item["price"]) * o.quantity * (100 - pct) / 100, 2)
    with db.connect() as c:
        order = c.execute(
            "INSERT INTO orders(buyer,user_id,product_id,quantity,total,address,delivery,payment,"
            "title,discount_pct,checkout_id,variant) "
            "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
            (user["name"], user["sub"], o.product_id, o.quantity, total, o.address, o.delivery, o.payment,
             item["title"], pct, o.checkout_id, o.variant.strip())).fetchone()
    seller = directory.user_info(item.get("seller_id"))
    if seller and seller.get("email"):
        mailer.send(seller["email"], f"OneMart: новый заказ №{order['id']}",
                    f"Здравствуйте, {seller['name']}!\n\nНовый заказ №{order['id']}: «{item['title']}», "
                    f"{o.quantity} шт., покупатель {user['name']}.\nСумма: {total} ₸.\n\nOneMart")
    return order

@app.get("/orders/my")
def my_orders(user: dict = Depends(current_user)):
    with db.connect() as c:
        return c.execute("SELECT * FROM orders WHERE user_id=%s ORDER BY id DESC LIMIT 100", (user["sub"],)).fetchall()

@app.get("/orders/sales")
def sales(user: dict = Depends(current_user)):
    if user.get("role") != "seller":
        raise HTTPException(403, "только для продавцов")
    with db.connect() as c:
        return c.execute(
            "SELECT o.id,o.product_id,o.title,o.variant,o.quantity,o.total,o.status,o.delivery,o.payment,"
            "o.address,o.buyer,o.created_at FROM orders o JOIN products p ON p.id=o.product_id "
            "WHERE p.seller_id=%s ORDER BY o.id DESC LIMIT 200", (user["sub"],)).fetchall()

@app.get("/internal/orders/purchased")
def purchased(user_id: int, product_id: int):
    with db.connect() as c:
        row = c.execute("SELECT 1 FROM orders WHERE user_id=%s AND product_id=%s LIMIT 1", (user_id, product_id)).fetchone()
    return {"purchased": row is not None}

# ---------- поддержка ----------
@app.post("/orders/support", status_code=201)
def support(t: Ticket, user: dict = Depends(current_user)):
    info = directory.user_info(user["sub"]) or {}
    with db.connect() as c:
        row = c.execute("INSERT INTO support_tickets(user_id,name,email,topic,message,order_id) VALUES(%s,%s,%s,%s,%s,%s) "
                        "RETURNING id,topic,message,order_id,status,created_at",
                        (user["sub"], user["name"], info.get("email"), t.topic, t.message, t.order_id)).fetchone()
    body = (f"Обращение №{row['id']} ({t.topic})\nОт: {user['name']} <{info.get('email')}>\n"
            f"Заказ: {t.order_id or '—'}\n\n{t.message}")
    mailer.send(os.environ.get("SUPPORT_EMAIL"), f"OneMart поддержка: обращение №{row['id']}", body)
    mailer.send(info.get("email"), f"OneMart: мы получили ваше обращение №{row['id']}",
                f"Здравствуйте, {user['name']}!\n\nВаше обращение №{row['id']} принято. Мы ответим на этот email.\n\nOneMart")
    return row

@app.get("/orders/support/my")
def my_tickets(user: dict = Depends(current_user)):
    with db.connect() as c:
        return c.execute("SELECT id,topic,message,order_id,status,created_at FROM support_tickets "
                         "WHERE user_id=%s ORDER BY id DESC LIMIT 50", (user["sub"],)).fetchall()

@app.get("/orders/{oid}")
def get(oid: int, user: dict = Depends(current_user)):
    with db.connect() as c:
        row = c.execute("SELECT * FROM orders WHERE id=%s AND user_id=%s", (oid, user["sub"])).fetchone()
    if not row:
        raise HTTPException(404, "not found")
    return row

def move(oid: int, src: str, dst: str, uid: int | None = None):
    with db.connect() as c:
        if uid is None:
            row = c.execute("UPDATE orders SET status=%s WHERE id=%s AND status=%s RETURNING *", (dst, oid, src)).fetchone()
        else:
            row = c.execute("UPDATE orders SET status=%s WHERE id=%s AND status=%s AND user_id=%s RETURNING *",
                            (dst, oid, src, uid)).fetchone()
    if not row:
        raise HTTPException(409, f"order is not in status '{src}'")
    return row

@app.post("/orders/{oid}/pay")
def pay(oid: int, user: dict = Depends(current_user)):
    # демо-оплата: платёжного шлюза нет, статус меняется после проверки формы карты в браузере
    return move(oid, "created", "paid", user["sub"])

@app.post("/orders/{oid}/ship", dependencies=[Depends(require_admin)])
def ship(oid: int):
    # отправить можно оплаченный заказ или заказ с оплатой наличными при получении
    with db.connect() as c:
        row = c.execute("UPDATE orders SET status='shipped' WHERE id=%s AND "
                        "(status='paid' OR (status='created' AND payment='cash')) RETURNING *", (oid,)).fetchone()
    if not row:
        raise HTTPException(409, "order cannot be shipped in its current status")
    return row
