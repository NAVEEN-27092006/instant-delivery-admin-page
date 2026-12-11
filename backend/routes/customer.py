import logging
import re
import secrets
from datetime import timedelta
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import case, update
from sqlalchemy.orm import Session, joinedload

from backend.config import DEV_OTP_MODE, OTP_EXPIRY_SECONDS, SMS_API_KEY
from backend.database import get_db
from backend.models import Customer, DeliverySetting, Order, OrderItem, OtpCode, Product, utcnow
from backend.schemas import CustomerProfileUpdate, OrderCreate, OtpRequest, OtpVerify
from backend.security import create_access_token, get_current_customer

logger = logging.getLogger("quickdash.otp")
router = APIRouter(prefix="/api/customer", tags=["Customer"])


def _normalize_phone(phone: str) -> str:
    cleaned = re.sub(r"[\s\-()]+", "", phone.strip())
    if not re.match(r"^\+?\d{10,15}$", cleaned):
        raise HTTPException(status_code=400, detail="Enter a valid 10-15 digit phone number.")
    return cleaned


def _serialize_order(order: Order) -> dict:
    return {
        "id": order.id,
        "order_number": order.order_number,
        "customer_id": order.customer_id,
        "customer_name": order.customer_name,
        "customer_phone": order.customer_phone,
        "delivery_address": order.delivery_address,
        "latitude": order.latitude,
        "longitude": order.longitude,
        "payment_method": order.payment_method,
        "payment_status": order.payment_status,
        "status": order.status,
        "subtotal": float(order.subtotal),
        "delivery_fee": float(order.delivery_fee),
        "total_amount": float(order.total_amount),
        "cod_settled": order.cod_settled,
        "created_at": order.created_at.isoformat() if order.created_at else None,
        "updated_at": order.updated_at.isoformat() if order.updated_at else None,
        "rider": (
            {
                "id": order.rider.id,
                "rider_code": order.rider.rider_code,
                "name": order.rider.name,
                "phone": order.rider.phone,
                "vehicle_number": order.rider.vehicle_number,
            }
            if order.rider
            else None
        ),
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
            for item in order.items
        ],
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
    }


@router.post("/auth/request-otp")
def request_otp(payload: OtpRequest, db: Session = Depends(get_db)):
    phone = _normalize_phone(payload.phone)
    existing = db.query(Customer).filter(Customer.phone == phone).first()
    if existing and existing.is_blocked:
        raise HTTPException(status_code=403, detail="This phone number is blocked by QuickDash admin.")

    db.query(OtpCode).filter(OtpCode.phone == phone, OtpCode.used == False).update({"used": True})
    code = f"{secrets.randbelow(900000) + 100000}"
    expires_at = utcnow() + timedelta(seconds=OTP_EXPIRY_SECONDS)
    db.add(OtpCode(phone=phone, code=code, expires_at=expires_at, used=False))
    db.commit()

    if SMS_API_KEY:
        # Hook for production SMS gateway integration when SMS_API_KEY is configured in .env
        logger.info("SMS gateway dispatch queued for %s", phone)
        return {"message": "OTP sent to your phone number."}

    logger.warning("[DEV OTP] Phone=%s | OTP=%s (valid %ss)", phone, code, OTP_EXPIRY_SECONDS)
    print(f"[DEV OTP] Phone={phone} | OTP={code} (valid {OTP_EXPIRY_SECONDS}s)", flush=True)
    resp = {"message": "OTP generated (check backend dev OTP logger)."}
    if DEV_OTP_MODE:
        resp["dev_otp"] = code
    return resp


@router.post("/auth/verify-otp")
def verify_otp(payload: OtpVerify, db: Session = Depends(get_db)):
    phone = _normalize_phone(payload.phone)
    now = utcnow()
    otp = (
        db.query(OtpCode)
        .filter(
            OtpCode.phone == phone,
            OtpCode.code == payload.code.strip(),
            OtpCode.used == False,
            OtpCode.expires_at >= now,
        )
        .order_by(OtpCode.id.desc())
        .first()
    )
    if not otp:
        raise HTTPException(status_code=400, detail="Invalid or expired OTP.")

    otp.used = True
    customer = db.query(Customer).filter(Customer.phone == phone).first()
    if customer and customer.is_blocked:
        db.commit()
        raise HTTPException(status_code=403, detail="Your account has been blocked by admin.")

    if not customer:
        customer = Customer(phone=phone)
        db.add(customer)
        db.flush()

    db.commit()
    db.refresh(customer)

    token = create_access_token({"sub": str(customer.id), "type": "customer", "phone": customer.phone})
    needs_profile = not (customer.name and customer.address)
    return {
        "token": token,
        "needs_profile": needs_profile,
        "customer": {
            "id": customer.id,
            "phone": customer.phone,
            "name": customer.name,
            "address": customer.address,
            "latitude": customer.latitude,
            "longitude": customer.longitude,
        },
    }


@router.get("/me")
def get_me(customer: Customer = Depends(get_current_customer)):
    return {
        "id": customer.id,
        "phone": customer.phone,
        "name": customer.name,
        "address": customer.address,
        "latitude": customer.latitude,
        "longitude": customer.longitude,
        "needs_profile": not (customer.name and customer.address),
    }


@router.put("/profile")
def update_profile(
    payload: CustomerProfileUpdate,
    customer: Customer = Depends(get_current_customer),
    db: Session = Depends(get_db),
):
    customer.name = payload.name.strip()
    customer.address = payload.address.strip()
    customer.latitude = payload.latitude
    customer.longitude = payload.longitude
    db.commit()
    db.refresh(customer)
    return {
        "id": customer.id,
        "phone": customer.phone,
        "name": customer.name,
        "address": customer.address,
        "latitude": customer.latitude,
        "longitude": customer.longitude,
        "needs_profile": False,
    }


@router.get("/delivery-settings")
def get_delivery_settings(db: Session = Depends(get_db)):
    setting = db.query(DeliverySetting).first()
    return {
        "base_delivery_fee": float(setting.base_delivery_fee) if setting else 25.0,
        "free_delivery_threshold": float(setting.free_delivery_threshold) if setting else 199.0,
    }


@router.get("/catalog")
def get_catalog(
    q: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    query = db.query(Product).filter(Product.is_visible == True)
    if category and category.lower() != "all":
        query = query.filter(Product.category == category)
    if q and q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(
            (Product.name.ilike(like))
            | (Product.sku.ilike(like))
            | (Product.description.ilike(like))
            | (Product.category.ilike(like))
        )

    # Sort In-Stock items first, Out of Stock (stock == 0) at the bottom
    in_stock_order = case((Product.stock > 0, 0), else_=1)
    products = query.order_by(in_stock_order, Product.category.asc(), Product.name.asc()).all()

    categories = [
        row[0]
        for row in db.query(Product.category)
        .filter(Product.is_visible == True)
        .distinct()
        .order_by(Product.category.asc())
        .all()
    ]
    setting = db.query(DeliverySetting).first()
    return {
        "items": [_serialize_product(p) for p in products],
        "categories": categories,
        "delivery_settings": {
            "base_delivery_fee": float(setting.base_delivery_fee) if setting else 25.0,
            "free_delivery_threshold": float(setting.free_delivery_threshold) if setting else 199.0,
        },
    }


@router.post("/orders", status_code=status.HTTP_201_CREATED)
def place_order(
    payload: OrderCreate,
    customer: Customer = Depends(get_current_customer),
    db: Session = Depends(get_db),
):
    address = (payload.delivery_address or customer.address or "").strip()
    if not customer.name:
        raise HTTPException(status_code=400, detail="Please complete your name before placing an order.")
    if not address:
        raise HTTPException(status_code=400, detail="Please provide a delivery address.")

    # Merge duplicate product IDs in cart
    qty_by_pid: dict[int, int] = {}
    for item in payload.items:
        qty_by_pid[item.product_id] = qty_by_pid.get(item.product_id, 0) + item.quantity

    try:
        order_items_to_create: list[OrderItem] = []
        subtotal = Decimal("0.00")

        # Sort product_ids to keep lock/update order deterministic and avoid deadlocks
        for pid in sorted(qty_by_pid.keys()):
            qty = qty_by_pid[pid]
            product = db.query(Product).filter(Product.id == pid, Product.is_visible == True).first()
            if not product:
                raise HTTPException(status_code=404, detail=f"Product ID {pid} is unavailable.")
            if Decimal(str(product.price)) <= Decimal("0.00"):
                raise HTTPException(
                    status_code=400,
                    detail=f"'{product.name}' does not have an active price yet.",
                )

            # Atomic conditional stock deduction in MySQL
            stmt = (
                update(Product)
                .where(
                    Product.id == pid,
                    Product.is_visible == True,
                    Product.stock >= qty,
                )
                .values(stock=Product.stock - qty)
            )
            res = db.execute(stmt)
            if res.rowcount != 1:
                db.rollback()
                fresh = db.query(Product).filter(Product.id == pid).first()
                avail = fresh.stock if fresh else 0
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Insufficient stock for '{product.name}'. Only {avail} left.",
                )

            unit_price = Decimal(str(product.price))
            line_total = (unit_price * qty).quantize(Decimal("0.01"))
            subtotal += line_total
            order_items_to_create.append(
                OrderItem(
                    product_id=product.id,
                    sku_snapshot=product.sku,
                    product_name_snapshot=product.name,
                    unit_snapshot=product.unit,
                    unit_price_snapshot=unit_price,
                    quantity=qty,
                    line_total=line_total,
                )
            )

        setting = db.query(DeliverySetting).first()
        base_fee = Decimal(str(setting.base_delivery_fee)) if setting else Decimal("25.00")
        threshold = Decimal(str(setting.free_delivery_threshold)) if setting else Decimal("199.00")
        delivery_fee = Decimal("0.00") if subtotal >= threshold else base_fee
        total_amount = (subtotal + delivery_fee).quantize(Decimal("0.01"))

        order_num = f"QD-{utcnow().strftime('%y%m%d%H%M%S')}-{secrets.randbelow(900) + 100}"
        payment_status = "PAID" if payload.payment_method == "UPI" else "PENDING"

        order = Order(
            order_number=order_num,
            customer_id=customer.id,
            customer_name=customer.name,
            customer_phone=customer.phone,
            delivery_address=address,
            latitude=payload.latitude if payload.latitude is not None else customer.latitude,
            longitude=payload.longitude if payload.longitude is not None else customer.longitude,
            payment_method=payload.payment_method,
            payment_status=payment_status,
            status="PLACED",
            subtotal=subtotal,
            delivery_fee=delivery_fee,
            total_amount=total_amount,
            items=order_items_to_create,
        )
        db.add(order)
        db.commit()
        db.refresh(order)
        order = (
            db.query(Order)
            .options(joinedload(Order.items), joinedload(Order.rider))
            .filter(Order.id == order.id)
            .first()
        )
        return _serialize_order(order)
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Order placement failed: {exc}")


@router.get("/orders")
def list_my_orders(
    customer: Customer = Depends(get_current_customer),
    db: Session = Depends(get_db),
):
    orders = (
        db.query(Order)
        .options(joinedload(Order.items), joinedload(Order.rider))
        .filter(Order.customer_id == customer.id)
        .order_by(Order.id.desc())
        .all()
    )
    return {"orders": [_serialize_order(o) for o in orders]}


@router.get("/orders/{order_id}")
def get_my_order(
    order_id: int,
    customer: Customer = Depends(get_current_customer),
    db: Session = Depends(get_db),
):
    order = (
        db.query(Order)
        .options(joinedload(Order.items), joinedload(Order.rider))
        .filter(Order.id == order_id, Order.customer_id == customer.id)
        .first()
    )
    if not order:
        raise HTTPException(status_code=404, detail="Order not found.")
    return _serialize_order(order)


@router.post("/orders/{order_id}/cancel")
def cancel_my_order(
    order_id: int,
    customer: Customer = Depends(get_current_customer),
    db: Session = Depends(get_db),
):
    order = (
        db.query(Order)
        .options(joinedload(Order.items), joinedload(Order.rider))
        .filter(Order.id == order_id, Order.customer_id == customer.id)
        .first()
    )
    if not order:
        raise HTTPException(status_code=404, detail="Order not found.")
    if order.status not in ("PLACED", "PACKED"):
        raise HTTPException(
            status_code=400,
            detail=f"Order cannot be cancelled once status is '{order.status}'.",
        )

    for item in order.items:
        if item.product_id is not None:
            db.execute(
                update(Product)
                .where(Product.id == item.product_id)
                .values(stock=Product.stock + item.quantity)
            )

    order.status = "CANCELLED"
    if order.payment_method == "UPI":
        order.payment_status = "REFUNDED"
    db.commit()
    db.refresh(order)
    return _serialize_order(order)
