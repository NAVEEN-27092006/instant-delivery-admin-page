from sqlalchemy.orm import Session
from backend.models import Admin, DeliverySetting
from backend.security import hash_password

INITIAL_ADMINS = [
    ("ADM-SUPER-01", "Super Admin", "super_admin", "Quick@Super2026"),
    ("ADM-STORE-01", "Store Admin", "store_admin", "Store@Hub2026"),
    ("ADM-FLEET-01", "Fleet Admin", "fleet_admin", "Fleet@Ops2026"),
    ("ADM-FIN-01", "Finance Admin", "finance_admin", "Fin@Payout2026"),
]


def seed_initial_admins_and_settings(db: Session) -> None:
    """Seed ONLY the 4 role-based Admin accounts and default delivery fee config. Zero fake data."""
    for admin_id, name, role, password in INITIAL_ADMINS:
        existing = db.query(Admin).filter(Admin.admin_id == admin_id).first()
        if not existing:
            db.add(
                Admin(
                    admin_id=admin_id,
                    name=name,
                    role=role,
                    password_hash=hash_password(password),
                    is_active=True,
                )
            )

    settings = db.query(DeliverySetting).first()
    if not settings:
        db.add(DeliverySetting(base_delivery_fee=25.00, free_delivery_threshold=199.00))

    db.commit()
