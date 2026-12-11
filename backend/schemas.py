from typing import Literal, Optional
from pydantic import BaseModel, Field


class OtpRequest(BaseModel):
    phone: str = Field(..., min_length=8, max_length=20)


class OtpVerify(BaseModel):
    phone: str = Field(..., min_length=8, max_length=20)
    code: str = Field(..., min_length=4, max_length=10)


class CustomerProfileUpdate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    address: str = Field(..., min_length=3, max_length=1000)
    latitude: Optional[float] = None
    longitude: Optional[float] = None


class OrderItemIn(BaseModel):
    product_id: int
    quantity: int = Field(..., ge=1, le=100)


class OrderCreate(BaseModel):
    payment_method: Literal["UPI", "COD"]
    delivery_address: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    items: list[OrderItemIn] = Field(..., min_length=1)


class AdminLogin(BaseModel):
    admin_id: str = Field(..., min_length=2, max_length=50)
    password: str = Field(..., min_length=4, max_length=128)


class AdminCreate(BaseModel):
    admin_id: str = Field(..., min_length=3, max_length=50)
    name: str = Field(..., min_length=2, max_length=120)
    role: Literal["super_admin", "store_admin", "fleet_admin", "finance_admin"]
    password: str = Field(..., min_length=6, max_length=128)


class AdminToggle(BaseModel):
    is_active: bool


class ProductCreate(BaseModel):
    sku: str = Field(..., min_length=2, max_length=50)
    name: str = Field(..., min_length=1, max_length=200)
    category: str = Field(..., min_length=1, max_length=120)
    product_type: Literal["Packaged", "Fresh"]
    unit: str = Field(..., min_length=1, max_length=60)
    description: Optional[str] = None
    ingredients: Optional[str] = None
    expiry_date: Optional[str] = None
    shelf_life: Optional[str] = None
    price: float = Field(0, ge=0)
    stock: int = Field(0, ge=0)
    is_visible: bool = True
    image_url: Optional[str] = None


class ProductUpdate(BaseModel):
    sku: Optional[str] = Field(None, min_length=2, max_length=50)
    name: Optional[str] = Field(None, min_length=1, max_length=200)
    category: Optional[str] = Field(None, min_length=1, max_length=120)
    product_type: Optional[Literal["Packaged", "Fresh"]] = None
    unit: Optional[str] = Field(None, min_length=1, max_length=60)
    description: Optional[str] = None
    ingredients: Optional[str] = None
    expiry_date: Optional[str] = None
    shelf_life: Optional[str] = None
    price: Optional[float] = Field(None, ge=0)
    stock: Optional[int] = Field(None, ge=0)
    is_visible: Optional[bool] = None
    image_url: Optional[str] = None


class RiderCreate(BaseModel):
    rider_code: str = Field(..., min_length=2, max_length=50)
    name: str = Field(..., min_length=2, max_length=120)
    phone: str = Field(..., min_length=8, max_length=20)
    vehicle_number: str = Field(..., min_length=2, max_length=50)


class RiderToggle(BaseModel):
    is_active: bool


class AssignRiderRequest(BaseModel):
    rider_id: int


class OrderStatusUpdate(BaseModel):
    status: Literal["PLACED", "PACKED", "OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"]


class CustomerBlockUpdate(BaseModel):
    is_blocked: bool


class DeliverySettingUpdate(BaseModel):
    base_delivery_fee: float = Field(..., ge=0)
    free_delivery_threshold: float = Field(..., ge=0)
