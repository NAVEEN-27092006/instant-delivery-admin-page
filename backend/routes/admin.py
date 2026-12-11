from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy import func, update
from sqlalchemy.orm import Session, joinedload

from backend.catalog_parser import parse_catalog_pdf
from backend.category_images import get_category_image_url
from backend.database import get_db
from backend.models import (
    Admin,
    Customer,
    DeliverySetting,
    Order,
    OrderItem,
    Product,
    Rider,
    utcnow,
)
from backend.schemas import (
    AdminCreate,
    AdminLogin,
    AdminToggle,
    AssignRiderRequest,
    CustomerBlockUpdate,
    DeliverySettingUpdate,
    OrderStatusUpdate,
    ProductCreate,
    ProductUpdate,
    RiderCreate,
    RiderToggle,
)
from backend.security import (
    create_access_token,
    get_current_admin,
    hash_password,
    require_roles,
    verify_password,
)
from backend.seed_catalog import upsert_catalog_items

router = APIRouter(prefix="/api/admin", tags=["Admin"])


def _serialize_admin(a: Admin) -> dict:
    return {
        "id": a.id,
        "admin_id": a.admin_id,
        "name": a.name,
        "role": a.role,
        "is_active": a.is_active,
        "created_at": a.created_at.isoformat() if a.created_at else None,
    }


def _serialize_product(p: Product) -> dict:
    return {
        "id": p.id,
        "sku": p.sku,
        "name": p.name,
        "category": p.category,
        "product_type": p.product_type,
        "unit": p.unit,
        "description": p.description,
        "ingredients": p.ingredients,
        "expiry_date": p.expiry_date,
        "shelf_life": p.shelf_life,
        "price": float(p.price),
        "stock": p.stock,
        "is_visible": p.is_visible,
        "image_url": p.image_url,
        "updated_at": p.updated_at.isoformat() if p.updated_at else None,
    }


def _serialize_order(o: Order) -> dict:
    return {
        "id": o.id,
        "order_number": o.order_number,
        "customer_id": o.customer_id,
        "customer_name": o.customer_name,
        "customer_phone": o.customer_phone,
        "delivery_address": o.delivery_address,
        "latitude": o.latitude,
        "longitude": o.longitude,
        "payment_method": o.payment_method,
        "payment_status": o.payment_status,
        "status": o.status,
        "subtotal": float(o.subtotal),
        "delivery_fee": float(o.delivery_fee),
        "total_amount": float(o.total_amount),
        "rider_id": o.rider_id,
        "rider": (
            {
                "id": o.rider.id,
                "rider_code": o.rider.rider_code,
                "name": o.rider.name,
                "phone": o.rider.phone,
                "vehicle_number": o.rider.vehicle_number,
            }
            if o.rider
            else None
        ),
        "cod_settled": o.cod_settled,
        "cod_settled_at": o.cod_settled_at.isoformat() if o.cod_settled_at else None,
        "created_at": o.created_at.isoformat() if o.created_at else None,
        "items": [
            {
                "id": item.id,
                "product_id": item.product_id,
                "sku": item.sku_snapshot,
                "name": item.product_name_snapshot,
                "unit": item.unit_snapshot,
                "unit_price": float(item.unit_price_snapshot),
                "quantity": item.quantity,
                "line_total": float(item.line_total),
            }
            for item in o.items
        ],
    }


# ---------- Admin Auth ----------
@router.post("/auth/login")
def admin_login(payload: AdminLogin, db: Session = Depends(get_db)):
    admin = db.query(Admin).filter(Admin.admin_id == payload.admin_id.strip()).first()
    if not admin or not verify_password(payload.password, admin.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid Admin ID or Password.")
    if not admin.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This Admin ID is disabled.")

    token = create_access_token(
        {
            "sub": str(admin.id),
            "type": "admin",
            "role": admin.role,
            "admin_id": admin.admin_id,
        }
    )
    return {"token": token, "admin": _serialize_admin(admin)}


@router.get("/me")
def admin_me(admin: Admin = Depends(get_current_admin)):
    return _serialize_admin(admin)


# ---------- Store Inventory & Catalog (super_admin, store_admin) ----------
@router.get("/products")
def list_admin_products(
    q: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    product_type: Optional[str] = Query(None),
    stock_filter: Optional[str] = Query("all"),
    admin: Admin = Depends(require_roles("super_admin", "store_admin")),
    db: Session = Depends(get_db),
):
    query = db.query(Product)
    if category and category != "all":
        query = query.filter(Product.category == category)
    if product_type and product_type != "all":
        query = query.filter(Product.product_type == product_type)
    if stock_filter == "in_stock":
        query = query.filter(Product.stock > 0)
    elif stock_filter == "out_of_stock":
        query = query.filter(Product.stock == 0)
    elif stock_filter == "low_stock":
        query = query.filter(Product.stock >= 1, Product.stock <= 5)
    if q and q.strip():
        like = f"%{q.strip()}%"
        query = query.filter((Product.name.ilike(like)) | (Product.sku.ilike(like)))

    items = query.order_by(Product.id.asc()).all()
    categories = [r[0] for r in db.query(Product.category).distinct().order_by(Product.category.asc()).all()]
    return {
        "items": [_serialize_product(p) for p in items],
        "total": len(items),
        "categories": categories,
    }


@router.post("/products", status_code=status.HTTP_201_CREATED)
def create_product(
    payload: ProductCreate,
    admin: Admin = Depends(require_roles("super_admin", "store_admin")),
    db: Session = Depends(get_db),
):
    sku = payload.sku.strip().upper()
    if db.query(Product).filter(Product.sku == sku).first():
        raise HTTPException(status_code=409, detail=f"SKU '{sku}' already exists.")

    image_url = (payload.image_url or "").strip() or get_category_image_url(payload.category)
    product = Product(
        sku=sku,
        name=payload.name.strip(),
        category=payload.category.strip(),
        product_type=payload.product_type,
        unit=payload.unit.strip(),
        description=payload.description.strip() if payload.description else None,
        ingredients=payload.ingredients.strip() if payload.product_type == "Packaged" and payload.ingredients else None,
        expiry_date=payload.expiry_date.strip() if payload.product_type == "Packaged" and payload.expiry_date else None,
        shelf_life=payload.shelf_life.strip() if payload.product_type == "Fresh" and payload.shelf_life else None,
        price=Decimal(str(payload.price)).quantize(Decimal("0.01")),
        stock=payload.stock,
        is_visible=payload.is_visible,
        image_url=image_url,
    )
    db.add(product)
    db.commit()
    db.refresh(product)
    return _serialize_product(product)


@router.patch("/products/{product_id}")
def update_product(
    product_id: int,
    payload: ProductUpdate,
    admin: Admin = Depends(require_roles("super_admin", "store_admin")),
    db: Session = Depends(get_db),
):
    product = db.query(Product).filter(Product.id == product_id).first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found.")

    data = payload.model_dump(exclude_unset=True)
    if "sku" in data and data["sku"] is not None:
        new_sku = data["sku"].strip().upper()
        dup = db.query(Product).filter(Product.sku == new_sku, Product.id != product_id).first()
        if dup:
            raise HTTPException(status_code=409, detail=f"SKU '{new_sku}' already exists.")
        product.sku = new_sku
    if "name" in data and data["name"] is not None:
        product.name = data["name"].strip()
    if "category" in data and data["category"] is not None:
        product.category = data["category"].strip()
    if "product_type" in data and data["product_type"] is not None:
        product.product_type = data["product_type"]
    if "unit" in data and data["unit"] is not None:
        product.unit = data["unit"].strip()
    if "description" in data:
        product.description = data["description"].strip() if data["description"] else None
    if "price" in data and data["price"] is not None:
        product.price = Decimal(str(data["price"])).quantize(Decimal("0.01"))
    if "stock" in data and data["stock"] is not None:
        product.stock = data["stock"]
    if "is_visible" in data and data["is_visible"] is not None:
        product.is_visible = data["is_visible"]
    if "image_url" in data:
        product.image_url = (data["image_url"] or "").strip() or get_category_image_url(product.category)

    # Enforce Dynamic Form rules for Packaged vs Fresh
    if product.product_type == "Packaged":
        if "ingredients" in data:
            product.ingredients = data["ingredients"].strip() if data["ingredients"] else None
        if "expiry_date" in data:
            product.expiry_date = data["expiry_date"].strip() if data["expiry_date"] else None
        product.shelf_life = None
    else:
        if "shelf_life" in data:
            product.shelf_life = data["shelf_life"].strip() if data["shelf_life"] else None
        product.ingredients = None
        product.expiry_date = None

    db.commit()
    db.refresh(product)
    return _serialize_product(product)


@router.delete("/products/{product_id}")
def delete_product(
    product_id: int,
    admin: Admin = Depends(require_roles("super_admin", "store_admin")),
    db: Session = Depends(get_db),
):
    product = db.query(Product).filter(Product.id == product_id).first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found.")

    # Preserve order_items snapshot permanently while unlinking FK safely
    db.query(OrderItem).filter(OrderItem.product_id == product_id).update({"product_id": None})
    db.delete(product)
    db.commit()
    return {"deleted": True, "product_id": product_id}


@router.post("/catalog/upload-pdf")
async def upload_catalog_pdf(
    file: UploadFile = File(...),
    admin: Admin = Depends(require_roles("super_admin", "store_admin")),
    db: Session = Depends(get_db),
):
    if not (file.filename or "").lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Please upload a valid .pdf file.")
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded PDF is empty.")

    parsed = parse_catalog_pdf(content)
    if not parsed:
        raise HTTPException(
            status_code=400,
            detail="Could not parse any catalog rows from the PDF. Ensure standard QuickDash table columns.",
        )
    summary = upsert_catalog_items(db, parsed)
    return {"message": "Catalog PDF imported successfully.", **summary}


# ---------- Live Orders & Fleet (super_admin, fleet_admin) ----------
@router.get("/orders")
def list_admin_orders(
    status_filter: Optional[str] = Query(None, alias="status"),
    since_id: Optional[int] = Query(None),
    admin: Admin = Depends(require_roles("super_admin", "fleet_admin")),
    db: Session = Depends(get_db),
):
    query = db.query(Order).options(joinedload(Order.items), joinedload(Order.rider))
    if status_filter and status_filter != "all":
        query = query.filter(Order.status == status_filter)
    if since_id is not None:
        query = query.filter(Order.id > since_id)
    orders = query.order_by(Order.id.desc()).all()
    latest_id = db.query(func.max(Order.id)).scalar() or 0
    return {"orders": [_serialize_order(o) for o in orders], "latest_order_id": latest_id}


@router.patch("/orders/{order_id}/assign-rider")
def assign_rider(
    order_id: int,
    payload: AssignRiderRequest,
    admin: Admin = Depends(require_roles("super_admin", "fleet_admin")),
    db: Session = Depends(get_db),
):
    order = (
        db.query(Order)
        .options(joinedload(Order.items), joinedload(Order.rider))
        .filter(Order.id == order_id)
        .first()
    )
    if not order:
        raise HTTPException(status_code=404, detail="Order not found.")
    if order.status in ("DELIVERED", "CANCELLED"):
        raise HTTPException(status_code=400, detail=f"Cannot assign rider to a {order.status} order.")

    rider = db.query(Rider).filter(Rider.id == payload.rider_id, Rider.is_active == True).first()
    if not rider:
        raise HTTPException(status_code=404, detail="Active rider not found.")

    order.rider_id = rider.id
    if order.status == "PLACED":
        order.status = "PACKED"
    db.commit()
    db.refresh(order)
    order = (
        db.query(Order)
        .options(joinedload(Order.items), joinedload(Order.rider))
        .filter(Order.id == order_id)
        .first()
    )
    return _serialize_order(order)


@router.patch("/orders/{order_id}/status")
def update_order_status(
    order_id: int,
    payload: OrderStatusUpdate,
    admin: Admin = Depends(require_roles("super_admin", "fleet_admin")),
    db: Session = Depends(get_db),
):
    order = (
        db.query(Order)
        .options(joinedload(Order.items), joinedload(Order.rider))
        .filter(Order.id == order_id)
        .first()
    )
    if not order:
        raise HTTPException(status_code=404, detail="Order not found.")

    prev_status = order.status
    new_status = payload.status
    if prev_status == "CANCELLED" and new_status != "CANCELLED":
        raise HTTPException(status_code=400, detail="Cannot reopen a cancelled order.")

    if new_status == "CANCELLED" and prev_status != "CANCELLED":
        for item in order.items:
            if item.product_id is not None:
                db.execute(
                    update(Product)
                    .where(Product.id == item.product_id)
                    .values(stock=Product.stock + item.quantity)
                )
        if order.payment_method == "UPI":
            order.payment_status = "REFUNDED"

    if new_status == "DELIVERED" and order.payment_method == "COD" and not order.cod_settled:
        order.payment_status = "COLLECTED"

    order.status = new_status
    db.commit()
    db.refresh(order)
    order = (
        db.query(Order)
        .options(joinedload(Order.items), joinedload(Order.rider))
        .filter(Order.id == order_id)
        .first()
    )
    return _serialize_order(order)


@router.get("/riders")
def list_riders(
    admin: Admin = Depends(require_roles("super_admin", "fleet_admin", "finance_admin")),
    db: Session = Depends(get_db),
):
    riders = db.query(Rider).order_by(Rider.id.desc()).all()
    results = []
    for r in riders:
        active_orders = (
            db.query(func.count(Order.id))
            .filter(Order.rider_id == r.id, Order.status.in_(["PLACED", "PACKED", "OUT_FOR_DELIVERY"]))
            .scalar()
            or 0
        )
        results.append(
            {
                "id": r.id,
                "rider_code": r.rider_code,
                "name": r.name,
                "phone": r.phone,
                "vehicle_number": r.vehicle_number,
                "is_active": r.is_active,
                "active_orders": active_orders,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
        )
    return {"riders": results}


@router.post("/riders", status_code=status.HTTP_201_CREATED)
def create_rider(
    payload: RiderCreate,
    admin: Admin = Depends(require_roles("super_admin", "fleet_admin")),
    db: Session = Depends(get_db),
):
    code = payload.rider_code.strip().upper()
    if db.query(Rider).filter(Rider.rider_code == code).first():
        raise HTTPException(status_code=409, detail=f"Rider ID '{code}' already exists.")
    rider = Rider(
        rider_code=code,
        name=payload.name.strip(),
        phone=payload.phone.strip(),
        vehicle_number=payload.vehicle_number.strip().upper(),
        is_active=True,
    )
    db.add(rider)
    db.commit()
    db.refresh(rider)
    return {
        "id": rider.id,
        "rider_code": rider.rider_code,
        "name": rider.name,
        "phone": rider.phone,
        "vehicle_number": rider.vehicle_number,
        "is_active": rider.is_active,
        "active_orders": 0,
    }


@router.patch("/riders/{rider_id}")
def toggle_rider(
    rider_id: int,
    payload: RiderToggle,
    admin: Admin = Depends(require_roles("super_admin", "fleet_admin")),
    db: Session = Depends(get_db),
):
    rider = db.query(Rider).filter(Rider.id == rider_id).first()
    if not rider:
        raise HTTPException(status_code=404, detail="Rider not found.")
    rider.is_active = payload.is_active
    db.commit()
    return {"id": rider.id, "is_active": rider.is_active}


# ---------- Super Admin Only: Customers, Admins, Delivery Settings ----------
@router.get("/customers")
def list_customers(
    admin: Admin = Depends(require_roles("super_admin")),
    db: Session = Depends(get_db),
):
    customers = db.query(Customer).order_by(Customer.id.desc()).all()
    rows = []
    for c in customers:
        order_count = db.query(func.count(Order.id)).filter(Order.customer_id == c.id).scalar() or 0
        total_spend = (
            db.query(func.coalesce(func.sum(Order.total_amount), 0))
            .filter(Order.customer_id == c.id, Order.status != "CANCELLED")
            .scalar()
        )
        rows.append(
            {
                "id": c.id,
                "phone": c.phone,
                "name": c.name,
                "address": c.address,
                "latitude": c.latitude,
                "longitude": c.longitude,
                "is_blocked": c.is_blocked,
                "order_count": int(order_count),
                "total_spend": float(total_spend or 0),
                "created_at": c.created_at.isoformat() if c.created_at else None,
            }
        )
    return {"customers": rows}


@router.patch("/customers/{customer_id}/block")
def block_unblock_customer(
    customer_id: int,
    payload: CustomerBlockUpdate,
    admin: Admin = Depends(require_roles("super_admin")),
    db: Session = Depends(get_db),
):
    customer = db.query(Customer).filter(Customer.id == customer_id).first()
    if not customer:
        raise HTTPException(status_code=404, detail="Customer not found.")
    customer.is_blocked = payload.is_blocked
    db.commit()
    return {"id": customer.id, "is_blocked": customer.is_blocked}


@router.get("/admins")
def list_admins(
    admin: Admin = Depends(require_roles("super_admin")),
    db: Session = Depends(get_db),
):
    admins = db.query(Admin).order_by(Admin.id.asc()).all()
    return {"admins": [_serialize_admin(a) for a in admins]}


@router.post("/admins", status_code=status.HTTP_201_CREATED)
def create_admin(
    payload: AdminCreate,
    admin: Admin = Depends(require_roles("super_admin")),
    db: Session = Depends(get_db),
):
    aid = payload.admin_id.strip().upper()
    if db.query(Admin).filter(Admin.admin_id == aid).first():
        raise HTTPException(status_code=409, detail=f"Admin ID '{aid}' already exists.")
    new_admin = Admin(
        admin_id=aid,
        name=payload.name.strip(),
        role=payload.role,
        password_hash=hash_password(payload.password),
        is_active=True,
    )
    db.add(new_admin)
    db.commit()
    db.refresh(new_admin)
    return _serialize_admin(new_admin)


@router.patch("/admins/{target_id}")
def toggle_admin(
    target_id: int,
    payload: AdminToggle,
    admin: Admin = Depends(require_roles("super_admin")),
    db: Session = Depends(get_db),
):
    target = db.query(Admin).filter(Admin.id == target_id).first()
    if not target:
        raise HTTPException(status_code=404, detail="Admin account not found.")
    if target.id == admin.id and not payload.is_active:
        raise HTTPException(status_code=400, detail="You cannot disable your own active Super Admin account.")
    target.is_active = payload.is_active
    db.commit()
    return _serialize_admin(target)


@router.get("/settings/delivery")
def get_admin_delivery_settings(
    admin: Admin = Depends(require_roles("super_admin")),
    db: Session = Depends(get_db),
):
    setting = db.query(DeliverySetting).first()
    return {
        "base_delivery_fee": float(setting.base_delivery_fee) if setting else 25.0,
        "free_delivery_threshold": float(setting.free_delivery_threshold) if setting else 199.0,
    }


@router.put("/settings/delivery")
def update_delivery_settings(
    payload: DeliverySettingUpdate,
    admin: Admin = Depends(require_roles("super_admin")),
    db: Session = Depends(get_db),
):
    setting = db.query(DeliverySetting).first()
    if not setting:
        setting = DeliverySetting()
        db.add(setting)
    setting.base_delivery_fee = Decimal(str(payload.base_delivery_fee)).quantize(Decimal("0.01"))
    setting.free_delivery_threshold = Decimal(str(payload.free_delivery_threshold)).quantize(Decimal("0.01"))
    db.commit()
    db.refresh(setting)
    return {
        "base_delivery_fee": float(setting.base_delivery_fee),
        "free_delivery_threshold": float(setting.free_delivery_threshold),
    }


# ---------- Finance & COD Settlement (super_admin, finance_admin) ----------
@router.get("/finance/summary")
def finance_summary(
    admin: Admin = Depends(require_roles("super_admin", "finance_admin")),
    db: Session = Depends(get_db),
):
    active_orders = (
        db.query(Order)
        .options(joinedload(Order.rider))
        .filter(Order.status != "CANCELLED")
        .all()
    )
    total_revenue = sum(float(o.total_amount) for o in active_orders)
    upi_revenue = sum(float(o.total_amount) for o in active_orders if o.payment_method == "UPI")
    cod_orders = [o for o in active_orders if o.payment_method == "COD"]
    cod_total = sum(float(o.total_amount) for o in cod_orders)
    cod_settled_total = sum(float(o.total_amount) for o in cod_orders if o.cod_settled)
    cod_collected_unsettled = sum(
        float(o.total_amount) for o in cod_orders if o.status == "DELIVERED" and not o.cod_settled
    )
    cod_in_transit = sum(
        float(o.total_amount) for o in cod_orders if o.status != "DELIVERED" and not o.cod_settled
    )

    rider_map: dict[int, dict] = {}
    for o in cod_orders:
        if not o.rider:
            continue
        rid = o.rider.id
        if rid not in rider_map:
            rider_map[rid] = {
                "rider_id": rid,
                "rider_code": o.rider.rider_code,
                "rider_name": o.rider.name,
                "phone": o.rider.phone,
                "unsettled_amount": 0.0,
                "unsettled_count": 0,
                "settled_amount": 0.0,
            }
        if o.cod_settled:
            rider_map[rid]["settled_amount"] += float(o.total_amount)
        elif o.status == "DELIVERED":
            rider_map[rid]["unsettled_amount"] += float(o.total_amount)
            rider_map[rid]["unsettled_count"] += 1

    return {
        "total_orders": len(active_orders),
        "delivered_orders": sum(1 for o in active_orders if o.status == "DELIVERED"),
        "total_revenue": round(total_revenue, 2),
        "upi_revenue": round(upi_revenue, 2),
        "cod_total": round(cod_total, 2),
        "cod_settled_total": round(cod_settled_total, 2),
        "cod_collected_unsettled": round(cod_collected_unsettled, 2),
        "cod_in_transit": round(cod_in_transit, 2),
        "rider_reconciliation": list(rider_map.values()),
    }


@router.get("/finance/orders")
def finance_orders(
    admin: Admin = Depends(require_roles("super_admin", "finance_admin")),
    db: Session = Depends(get_db),
):
    orders = (
        db.query(Order)
        .options(joinedload(Order.items), joinedload(Order.rider))
        .order_by(Order.id.desc())
        .all()
    )
    return {"orders": [_serialize_order(o) for o in orders]}


@router.post("/finance/orders/{order_id}/settle-cod")
def settle_cod_order(
    order_id: int,
    admin: Admin = Depends(require_roles("super_admin", "finance_admin")),
    db: Session = Depends(get_db),
):
    order = db.query(Order).filter(Order.id == order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found.")
    if order.payment_method != "COD":
        raise HTTPException(status_code=400, detail="Only COD orders require COD settlement.")
    if order.status != "DELIVERED":
        raise HTTPException(status_code=400, detail="COD can only be settled after order is DELIVERED.")
    if order.cod_settled:
        raise HTTPException(status_code=400, detail="Order COD is already settled.")

    order.cod_settled = True
    order.cod_settled_at = utcnow()
    order.payment_status = "SETTLED"
    db.commit()
    return {"order_id": order.id, "cod_settled": True, "payment_status": order.payment_status}


@router.post("/finance/riders/{rider_id}/settle-all")
def settle_rider_cod(
    rider_id: int,
    admin: Admin = Depends(require_roles("super_admin", "finance_admin")),
    db: Session = Depends(get_db),
):
    orders = (
        db.query(Order)
        .filter(
            Order.rider_id == rider_id,
            Order.payment_method == "COD",
            Order.status == "DELIVERED",
            Order.cod_settled == False,
        )
        .all()
    )
    if not orders:
        raise HTTPException(status_code=404, detail="No unsettled delivered COD orders for this rider.")
    now = utcnow()
    total_settled = 0.0
    for o in orders:
        o.cod_settled = True
        o.cod_settled_at = now
        o.payment_status = "SETTLED"
        total_settled += float(o.total_amount)
    db.commit()
    return {"rider_id": rider_id, "settled_count": len(orders), "settled_amount": round(total_settled, 2)}
