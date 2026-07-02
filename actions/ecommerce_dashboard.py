# actions/ecommerce_dashboard.py
# JARVIS Ecommerce Dashboard — Firebase Firestore connector
# Configured for YOUR store:
#   collections : orders | users | products
#   order fields: status, total, createdAt, fullName, email, items
#   product fields: name, stock, price
#   user fields:  name, email, createdAt
#   statuses:     pending → processing → shipped → delivered
#
# Actions:
#   summary        — full snapshot (used in daily briefing)
#   notifications  — urgent alerts only: new orders + low stock + signups
#   orders         — list orders for a period
#   new_orders     — orders since last JARVIS check
#   order_detail   — full breakdown of one order
#   update_order   — change order status in Firestore
#   customers      — new signups + totals
#   low_stock      — products below threshold
#   out_of_stock   — products at zero
#   update_stock   — write new stock qty to Firestore
#   revenue        — sales totals + averages
#   top_products   — best sellers by units sold

import json
from datetime import datetime, timedelta, timezone
from pathlib  import Path

BASE_DIR    = Path(__file__).resolve().parent.parent
API_CONFIG  = BASE_DIR / "config" / "api_keys.json"
SHOP_CONFIG = BASE_DIR / "config" / "shop_config.json"
LAST_CHECK  = BASE_DIR / "data"   / "shop_last_check.json"

# ── your confirmed field names ─────────────────────────────────────────────────
# Loaded from shop_config.json — override anything here if your fields change
_DEFAULT_CFG = {
    "collections": {
        "orders":   "orders",
        "users":    "users",
        "products": "products",
    },
    "fields": {
        "order_status":   "status",
        "order_total":    "total",
        "order_date":     "createdAt",
        "order_customer": "fullName",
        "order_email":    "email",
        "order_items":    "items",
        "product_name":   "name",
        "product_stock":  "stock",
        "product_price":  "price",
        "user_created":   "createdAt",
        "user_name":      "name",
        "user_email":     "email",
    },
    "low_stock_threshold": 5,
    "order_statuses": {
        "new":        ["pending"],
        "processing": ["processing"],
        "shipped":    ["shipped"],
        "delivered":  ["delivered"],
        "cancelled":  ["cancelled"],
    },
}


def _load_cfg() -> dict:
    cfg = dict(_DEFAULT_CFG)
    if SHOP_CONFIG.exists():
        try:
            loaded = json.loads(SHOP_CONFIG.read_text())
            for k, v in loaded.items():
                if k.startswith("_"):
                    continue
                if isinstance(v, dict) and k in cfg:
                    cfg[k] = {**cfg[k], **v}
                else:
                    cfg[k] = v
        except Exception as e:
            print(f"[Shop] Config error: {e}")
    return cfg


# ── Firebase connection ────────────────────────────────────────────────────────
def _get_db():
    """
    Returns authenticated Firestore client.
    Requires: config/firebase_service_account.json
    Download from: Firebase Console → ⚙️ Project Settings → Service Accounts
                   → Generate new private key
    """
    try:
        import firebase_admin
        from firebase_admin import credentials, firestore

        if not firebase_admin._apps:
            sa_path = BASE_DIR / "config" / "firebase_service_account.json"
            if not sa_path.exists():
                raise FileNotFoundError(
                    "Firebase service account not found.\n"
                    "Download it from Firebase Console → Project Settings → "
                    "Service Accounts → Generate new private key.\n"
                    f"Save it to: {sa_path}"
                )
            firebase_admin.initialize_app(credentials.Certificate(str(sa_path)))

        return firestore.client()

    except ImportError:
        raise ImportError(
            "Firebase Admin SDK not installed.\n"
            "Run: pip install firebase-admin"
        )


# ── timestamp helpers ──────────────────────────────────────────────────────────
def _to_dt(val) -> datetime | None:
    if val is None:
        return None
    try:
        if hasattr(val, "timestamp"):   # Firestore Timestamp
            return datetime.fromtimestamp(val.timestamp(), tz=timezone.utc)
        if isinstance(val, datetime):
            return val if val.tzinfo else val.replace(tzinfo=timezone.utc)
        if isinstance(val, (int, float)):
            ts = val / 1000 if val > 1e10 else val
            return datetime.fromtimestamp(ts, tz=timezone.utc)
        if isinstance(val, str):
            return datetime.fromisoformat(val.replace("Z", "+00:00"))
    except Exception:
        pass
    return None

def _fmt(val) -> str:
    dt = _to_dt(val)
    if dt:
        local = dt + timedelta(hours=3)   # EAT (UTC+3)
        return local.strftime("%b %d, %I:%M %p")
    return str(val)[:16] if val else "—"

def _now() -> datetime:
    return datetime.now(tz=timezone.utc)

def _period_start(period: str) -> datetime:
    now   = _now()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "today":       return today
    if period == "week":        return today - timedelta(days=today.weekday())
    if period == "month":       return today.replace(day=1)
    if period == "last_month":
        first = today.replace(day=1)
        return (first - timedelta(days=1)).replace(day=1)
    return today - timedelta(days=30)


# ── last-check tracker ─────────────────────────────────────────────────────────
def _get_last_check() -> datetime:
    try:
        if LAST_CHECK.exists():
            ts = json.loads(LAST_CHECK.read_text()).get("last_check", "")
            if ts:
                return datetime.fromisoformat(ts)
    except Exception:
        pass
    return datetime(2000, 1, 1, tzinfo=timezone.utc)

def _save_last_check():
    LAST_CHECK.parent.mkdir(parents=True, exist_ok=True)
    LAST_CHECK.write_text(json.dumps({"last_check": _now().isoformat()}))


# ── Firestore fetchers ─────────────────────────────────────────────────────────
def _orders(db, cfg, limit=100) -> list[dict]:
    f    = cfg["fields"]
    docs = (db.collection(cfg["collections"]["orders"])
              .order_by(f["order_date"], direction="DESCENDING")
              .limit(limit)
              .stream())
    result = []
    for doc in docs:
        d = doc.to_dict()
        d["_id"] = doc.id
        result.append(d)
    return result

def _products(db, cfg) -> list[dict]:
    docs = db.collection(cfg["collections"]["products"]).stream()
    result = []
    for doc in docs:
        d = doc.to_dict()
        d["_id"] = doc.id
        result.append(d)
    return result

def _users(db, cfg, limit=200) -> list[dict]:
    f = cfg["fields"]
    try:
        docs = (db.collection(cfg["collections"]["users"])
                  .order_by(f["user_created"], direction="DESCENDING")
                  .limit(limit)
                  .stream())
    except Exception:
        docs = db.collection(cfg["collections"]["users"]).limit(limit).stream()
    result = []
    for doc in docs:
        d = doc.to_dict()
        d["_id"] = doc.id
        result.append(d)
    return result

def _norm_status(raw: str, cfg: dict) -> str:
    raw_lo = (raw or "").lower().strip()
    for canonical, variants in cfg["order_statuses"].items():
        if raw_lo in [v.lower() for v in variants] or raw_lo == canonical:
            return canonical
    return raw_lo or "unknown"


# ── ACTION: notifications (used by daily briefing) ────────────────────────────
def _action_notifications(db, cfg) -> str:
    f         = cfg["fields"]
    threshold = cfg["low_stock_threshold"]
    today     = _now().replace(hour=0, minute=0, second=0, microsecond=0)

    orders   = _orders(db, cfg, limit=100)
    products = _products(db, cfg)
    users    = _users(db, cfg, limit=100)

    # Filter to today
    new_orders = [o for o in orders
                  if _to_dt(o.get(f["order_date"])) and
                     _to_dt(o.get(f["order_date"])) >= today]
    pending    = [o for o in new_orders
                  if _norm_status(o.get(f["order_status"], ""), cfg) in ("new", "processing")]
    low_stock  = [p for p in products
                  if 0 < int(p.get(f["product_stock"], 0) or 0) <= threshold]
    out_stock  = [p for p in products
                  if int(p.get(f["product_stock"], 0) or 0) == 0]
    new_users  = [u for u in users
                  if _to_dt(u.get(f["user_created"])) and
                     _to_dt(u.get(f["user_created"])) >= today]

    rev_today  = sum(float(o.get(f["order_total"], 0) or 0) for o in new_orders)
    _save_last_check()

    if not any([new_orders, low_stock, out_stock, new_users]):
        return "Store is quiet — no new orders, signups, or stock alerts today."

    lines = ["🛍️  Store Update:"]

    if new_orders:
        lines.append(f"\n📦 {len(new_orders)} new order(s) today — Ksh {rev_today:,.2f}")
        if pending:
            lines.append(f"   ⚡ {len(pending)} still need processing")
        for o in new_orders[:3]:
            name  = o.get(f["order_customer"], o.get(f["order_email"], "Customer"))
            total = o.get(f["order_total"], "?")
            t     = _fmt(o.get(f["order_date"]))
            lines.append(f"   • {name} — Ksh {total} at {t}")
        if len(new_orders) > 3:
            lines.append(f"   ...and {len(new_orders) - 3} more")

    if new_users:
        lines.append(f"\n👥 {len(new_users)} new signup(s) today")
        for u in new_users[:3]:
            uname = u.get(f["user_name"], u.get(f["user_email"], "—"))
            lines.append(f"   • {uname}")

    if out_stock:
        lines.append(f"\n🚨 {len(out_stock)} product(s) OUT OF STOCK:")
        for p in out_stock[:4]:
            lines.append(f"   • {p.get(f['product_name'], p['_id'])}")

    if low_stock:
        lines.append(f"\n⚠️  {len(low_stock)} product(s) running low (≤{threshold}):")
        for p in sorted(low_stock, key=lambda x: int(x.get(f["product_stock"], 0) or 0))[:4]:
            qty = p.get(f["product_stock"], 0)
            lines.append(f"   • {p.get(f['product_name'], p['_id'])} — {qty} left")

    return "\n".join(lines)


# ── ACTION: summary ────────────────────────────────────────────────────────────
def _action_summary(db, cfg) -> str:
    f         = cfg["fields"]
    threshold = cfg["low_stock_threshold"]
    today     = _now().replace(hour=0, minute=0, second=0, microsecond=0)

    all_orders  = _orders(db, cfg, limit=200)
    all_products = _products(db, cfg)
    all_users   = _users(db, cfg, limit=200)

    new_today   = [o for o in all_orders
                   if _to_dt(o.get(f["order_date"])) and
                      _to_dt(o.get(f["order_date"])) >= today]
    rev_today   = sum(float(o.get(f["order_total"], 0) or 0) for o in new_today)
    rev_total   = sum(float(o.get(f["order_total"], 0) or 0) for o in all_orders)

    status_counts: dict[str, int] = {}
    for o in all_orders:
        s = _norm_status(o.get(f["order_status"], ""), cfg)
        status_counts[s] = status_counts.get(s, 0) + 1

    low_stock  = [p for p in all_products if 0 < int(p.get(f["product_stock"], 0) or 0) <= threshold]
    out_stock  = [p for p in all_products if int(p.get(f["product_stock"], 0) or 0) == 0]
    new_users  = [u for u in all_users
                  if _to_dt(u.get(f["user_created"])) and
                     _to_dt(u.get(f["user_created"])) >= today]

    lines = ["🛍️  Store Dashboard:"]

    lines.append(f"\n📦 Orders:")
    lines.append(f"   Today:          {len(new_today)}  (Ksh {rev_today:,.2f})")
    lines.append(f"   Total loaded:   {len(all_orders)}")
    lines.append(f"   Total revenue:  Ksh {rev_total:,.2f}")
    for status, count in sorted(status_counts.items()):
        lines.append(f"   {status.capitalize():14} {count}")

    if new_today:
        lines.append("   Latest:")
        for o in new_today[:3]:
            name  = o.get(f["order_customer"], o.get(f["order_email"], "Customer"))
            total = o.get(f["order_total"], "?")
            t     = _fmt(o.get(f["order_date"]))
            lines.append(f"   • {name} — Ksh {total}  {t}")

    lines.append(f"\n👥 Customers:")
    lines.append(f"   New today:   {len(new_users)}")
    lines.append(f"   Total:       {len(all_users)}")
    if new_users:
        for u in new_users[:3]:
            lines.append(f"   • {u.get(f['user_name'], u.get(f['user_email'], '—'))}")

    lines.append(f"\n📊 Inventory:")
    lines.append(f"   Total products: {len(all_products)}")
    lines.append(f"   Low stock:      {len(low_stock)}")
    lines.append(f"   Out of stock:   {len(out_stock)}")
    if out_stock:
        lines.append("   🚨 Out of stock:")
        for p in out_stock[:4]:
            lines.append(f"      • {p.get(f['product_name'], p['_id'])}")
    if low_stock:
        lines.append("   ⚠️  Low stock:")
        for p in sorted(low_stock, key=lambda x: int(x.get(f["product_stock"], 0) or 0))[:4]:
            qty = p.get(f["product_stock"], 0)
            lines.append(f"      • {p.get(f['product_name'], p['_id'])} — {qty} left")

    return "\n".join(lines)


# ── ACTION: orders ─────────────────────────────────────────────────────────────
def _action_orders(db, cfg, period="today", limit=20) -> str:
    f        = cfg["fields"]
    start    = _period_start(period)
    all_ord  = _orders(db, cfg, limit=200)
    filtered = [o for o in all_ord
                if not _to_dt(o.get(f["order_date"])) or
                   _to_dt(o.get(f["order_date"])) >= start]

    if not filtered:
        return f"No orders found for {period}."

    lines = [f"Orders ({period}) — {len(filtered)} total:"]
    for o in filtered[:limit]:
        name   = o.get(f["order_customer"], o.get(f["order_email"], "—"))
        total  = o.get(f["order_total"], "?")
        status = _norm_status(o.get(f["order_status"], ""), cfg)
        t      = _fmt(o.get(f["order_date"]))
        oid    = o["_id"][:8]
        lines.append(f"  [{oid}]  {name:22}  Ksh {str(total):>8}  {status:12}  {t}")
    return "\n".join(lines)


# ── ACTION: new_orders ─────────────────────────────────────────────────────────
def _action_new_orders(db, cfg) -> str:
    f          = cfg["fields"]
    last_check = _get_last_check()
    all_ord    = _orders(db, cfg, limit=50)
    new        = [o for o in all_ord
                  if _to_dt(o.get(f["order_date"])) and
                     _to_dt(o.get(f["order_date"])) > last_check]
    _save_last_check()

    if not new:
        return "No new orders since last check."

    lines = [f"{len(new)} new order(s):"]
    for o in new:
        name  = o.get(f["order_customer"], o.get(f["order_email"], "Customer"))
        total = o.get(f["order_total"], "?")
        items = o.get(f["order_items"], [])
        count = len(items) if isinstance(items, list) else "?"
        t     = _fmt(o.get(f["order_date"]))
        lines.append(f"  • {name} — Ksh {total} ({count} items) at {t}")
    return "\n".join(lines)


# ── ACTION: order_detail ───────────────────────────────────────────────────────
def _action_order_detail(db, cfg, order_id: str) -> str:
    f   = cfg["fields"]
    col = cfg["collections"]["orders"]

    # Try direct lookup first
    doc = db.collection(col).document(order_id).get()
    if doc.exists:
        o = doc.to_dict()
        o["_id"] = doc.id
    else:
        # Search by partial ID
        matches = [o for o in _orders(db, cfg, 50)
                   if order_id.lower() in o["_id"].lower()]
        if not matches:
            return f"Order '{order_id}' not found."
        o = matches[0]

    lines = [f"Order: {o['_id']}"]
    lines.append(f"  Customer:  {o.get(f['order_customer'], o.get(f['order_email'], '—'))}")
    lines.append(f"  Status:    {_norm_status(o.get(f['order_status'], ''), cfg)}")
    lines.append(f"  Total:     Ksh {o.get(f['order_total'], '?')}")
    lines.append(f"  Date:      {_fmt(o.get(f['order_date']))}")

    # Items
    items = o.get(f["order_items"], [])
    if isinstance(items, list) and items:
        lines.append(f"  Items ({len(items)}):")
        for item in items[:10]:
            if isinstance(item, dict):
                iname = item.get("name", item.get("productName", item.get("title", "Item")))
                qty   = item.get("quantity", item.get("qty", 1))
                price = item.get("price", "")
                lines.append(f"    • {iname} x{qty}" + (f" @ Ksh {price}" if price else ""))

    # Extra useful fields
    for key in ["phone", "address", "deliveryAddress", "shippingAddress",
                "notes", "paymentMethod", "email"]:
        if o.get(key):
            lines.append(f"  {key}: {o[key]}")

    return "\n".join(lines)


# ── ACTION: update_order ───────────────────────────────────────────────────────
def _action_update_order(db, cfg, order_id: str, new_status: str) -> str:
    f   = cfg["fields"]
    col = cfg["collections"]["orders"]
    try:
        db.collection(col).document(order_id).update({
            f["order_status"]: new_status,
            "updatedAt":       _now().isoformat(),
            "updatedBy":       "JARVIS",
        })
        return f"Order {order_id[:8]} updated to '{new_status}'."
    except Exception as e:
        return f"Update failed: {e}"


# ── ACTION: customers ──────────────────────────────────────────────────────────
def _action_customers(db, cfg, period="today") -> str:
    f     = cfg["fields"]
    start = _period_start(period)
    users = _users(db, cfg, limit=300)
    new   = [u for u in users
             if _to_dt(u.get(f["user_created"])) and
                _to_dt(u.get(f["user_created"])) >= start]

    lines = [f"Customers ({period}):"]
    lines.append(f"  New signups: {len(new)}")
    lines.append(f"  Total:       {len(users)}")
    if new:
        lines.append("  New customers:")
        for u in new[:10]:
            name  = u.get(f["user_name"], "—")
            email = u.get(f["user_email"], "")
            t     = _fmt(u.get(f["user_created"]))
            lines.append(f"    • {name:22}  {email:30}  {t}")
    return "\n".join(lines)


# ── ACTION: low_stock ──────────────────────────────────────────────────────────
def _action_low_stock(db, cfg, out_only=False) -> str:
    f         = cfg["fields"]
    threshold = 0 if out_only else cfg["low_stock_threshold"]
    products  = _products(db, cfg)

    out = [p for p in products if int(p.get(f["product_stock"], 0) or 0) == 0]
    low = [] if out_only else sorted(
        [p for p in products if 0 < int(p.get(f["product_stock"], 0) or 0) <= threshold],
        key=lambda p: int(p.get(f["product_stock"], 0) or 0)
    )

    if not out and not low:
        label = "All products are well stocked." if not out_only else "No products are out of stock."
        return label

    lines = []
    if out:
        lines.append(f"🚨 Out of stock ({len(out)}):")
        for p in out:
            lines.append(f"  • {p.get(f['product_name'], p['_id'])}")
    if low:
        lines.append(f"⚠️  Low stock — {len(low)} product(s) at or below {threshold} units:")
        for p in low:
            qty   = p.get(f["product_stock"], 0)
            price = p.get(f["product_price"], "")
            name  = p.get(f["product_name"], p["_id"])
            lines.append(f"  • {name:30}  {qty} units left"
                         + (f"  @ Ksh {price}" if price else ""))
    return "\n".join(lines)


# ── ACTION: update_stock ───────────────────────────────────────────────────────
def _action_update_stock(db, cfg, product_name: str, quantity: int) -> str:
    f        = cfg["fields"]
    col      = cfg["collections"]["products"]
    products = _products(db, cfg)
    matches  = [p for p in products
                if product_name.lower() in p.get(f["product_name"], "").lower()]

    if not matches:
        return f"No product found matching '{product_name}'."

    p = matches[0]
    db.collection(col).document(p["_id"]).update({
        f["product_stock"]: quantity,
        "updatedAt":        _now().isoformat(),
        "updatedBy":        "JARVIS",
    })
    old_qty = p.get(f["product_stock"], "?")
    return (f"Stock updated for '{p.get(f['product_name'])}': "
            f"{old_qty} → {quantity} units.")


# ── ACTION: revenue ────────────────────────────────────────────────────────────
def _action_revenue(db, cfg, period="month") -> str:
    f        = cfg["fields"]
    start    = _period_start(period)
    all_ord  = _orders(db, cfg, limit=500)
    filtered = [o for o in all_ord
                if _to_dt(o.get(f["order_date"])) and
                   _to_dt(o.get(f["order_date"])) >= start]

    if not filtered:
        return f"No orders found for {period}."

    total     = sum(float(o.get(f["order_total"], 0) or 0) for o in filtered)
    delivered = [o for o in filtered if _norm_status(o.get(f["order_status"], ""), cfg) == "delivered"]
    pending   = [o for o in filtered if _norm_status(o.get(f["order_status"], ""), cfg) in ("new", "processing")]
    avg       = total / len(filtered) if filtered else 0

    lines = [f"Revenue ({period}):"]
    lines.append(f"  Total revenue:       Ksh {total:,.2f}")
    lines.append(f"  Orders:              {len(filtered)}")
    lines.append(f"  Average order value: Ksh {avg:,.2f}")
    lines.append(f"  Delivered:           {len(delivered)}")
    lines.append(f"  Pending/Processing:  {len(pending)}")
    return "\n".join(lines)


# ── ACTION: top_products ───────────────────────────────────────────────────────
def _action_top_products(db, cfg, period="month", limit=5) -> str:
    f        = cfg["fields"]
    start    = _period_start(period)
    all_ord  = _orders(db, cfg, limit=300)
    filtered = [o for o in all_ord
                if _to_dt(o.get(f["order_date"])) and
                   _to_dt(o.get(f["order_date"])) >= start]

    sales: dict[str, int] = {}
    for o in filtered:
        items = o.get(f["order_items"], [])
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict):
                    name = item.get("name", item.get("productName",
                           item.get("title", "Unknown")))
                    qty  = int(item.get("quantity", item.get("qty", 1)) or 1)
                    sales[name] = sales.get(name, 0) + qty

    if not sales:
        return f"No product-level sales data found for {period}."

    top   = sorted(sales.items(), key=lambda x: x[1], reverse=True)[:limit]
    lines = [f"Top {len(top)} products ({period}):"]
    for i, (name, qty) in enumerate(top, 1):
        lines.append(f"  {i}. {name:35}  {qty} sold")
    return "\n".join(lines)


# ── entry point ────────────────────────────────────────────────────────────────
def ecommerce_dashboard(parameters: dict, player=None) -> str:
    action     = parameters.get("action",   "summary").lower()
    period     = parameters.get("period",   "today").lower()
    order_id   = parameters.get("order_id", "").strip()
    new_status = parameters.get("status",   "").strip()
    product    = parameters.get("product",  "").strip()
    quantity   = int(parameters.get("quantity", 0))
    limit      = int(parameters.get("limit", 10))

    print(f"[Shop] action={action} period={period}")
    if player:
        player.write_log(f"[shop] {action}")
        player.set_state("THINKING")

    try:
        db  = _get_db()
        cfg = _load_cfg()

        if   action == "summary":
            return _action_summary(db, cfg)
        elif action == "notifications":
            return _action_notifications(db, cfg)
        elif action == "orders":
            return _action_orders(db, cfg, period, limit)
        elif action == "new_orders":
            return _action_new_orders(db, cfg)
        elif action == "order_detail":
            if not order_id:
                return "Please provide an order ID."
            return _action_order_detail(db, cfg, order_id)
        elif action == "update_order":
            if not order_id or not new_status:
                return "Please provide order_id and new status."
            return _action_update_order(db, cfg, order_id, new_status)
        elif action == "customers":
            return _action_customers(db, cfg, period)
        elif action == "low_stock":
            return _action_low_stock(db, cfg)
        elif action == "out_of_stock":
            return _action_low_stock(db, cfg, out_only=True)
        elif action == "update_stock":
            if not product or quantity < 0:
                return "Please provide product name and quantity."
            return _action_update_stock(db, cfg, product, quantity)
        elif action == "revenue":
            return _action_revenue(db, cfg, period)
        elif action == "top_products":
            return _action_top_products(db, cfg, period, limit)
        else:
            return (f"Unknown action '{action}'. Try: summary, notifications, orders, "
                    "new_orders, order_detail, update_order, customers, low_stock, "
                    "out_of_stock, revenue, top_products, update_stock.")

    except (FileNotFoundError, ImportError) as e:
        return str(e)
    except Exception as e:
        import traceback
        traceback.print_exc()
        err = f"Store error: {e}"
        print(f"[Shop] ❌ {err}")
        if player:
            player.write_log(f"[shop] ERROR: {err}")
        return err