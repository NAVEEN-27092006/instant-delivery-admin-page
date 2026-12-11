import argparse
from pathlib import Path
from sqlalchemy.orm import Session

from backend.category_images import ensure_category_svg_assets
from backend.catalog_parser import parse_catalog_pdf
from backend.database import Base, get_engine, get_session_local
from backend.models import Product
from backend.seed_admins import seed_initial_admins_and_settings

DEFAULT_PDF_PATH = Path(__file__).resolve().parent.parent / "docs" / "master_catalog_400_products.pdf"


def upsert_catalog_items(db: Session, parsed_items: list[dict]) -> dict:
    """
    Insert parsed catalog products into MySQL with stock = 0 by default.
    If SKU already exists, update metadata without overwriting existing stock, price, or visibility.
    """
    inserted = 0
    updated = 0
    for item in parsed_items:
        existing = db.query(Product).filter(Product.sku == item["sku"]).first()
        if existing:
            existing.name = item["name"]
            existing.category = item["category"]
            existing.product_type = item["product_type"]
            existing.unit = item["unit"]
            existing.description = item["description"]
            existing.ingredients = item["ingredients"]
            existing.shelf_life = item["shelf_life"]
            if not existing.image_url:
                existing.image_url = item["image_url"]
            updated += 1
        else:
            db.add(
                Product(
                    sku=item["sku"],
                    name=item["name"],
                    category=item["category"],
                    product_type=item["product_type"],
                    unit=item["unit"],
                    description=item["description"],
                    ingredients=item["ingredients"],
                    shelf_life=item["shelf_life"],
                    price=0.00,
                    stock=0,
                    is_visible=True,
                    image_url=item["image_url"],
                )
            )
            inserted += 1
    db.commit()
    return {"total_parsed": len(parsed_items), "inserted": inserted, "updated": updated}


def main():
    parser = argparse.ArgumentParser(description="Seed QuickDash 400+ Master Catalog from PDF into Remote MySQL.")
    parser.add_argument(
        "--pdf",
        type=Path,
        default=DEFAULT_PDF_PATH,
        help="Path to master catalog PDF (default: docs/master_catalog_400_products.pdf)",
    )
    args = parser.parse_args()

    if not args.pdf.exists():
        raise FileNotFoundError(
            f"Catalog PDF not found at {args.pdf}. Place master_catalog_400_products.pdf in docs/ "
            "or pass --pdf <path>."
        )

    ensure_category_svg_assets()
    engine = get_engine()
    Base.metadata.create_all(bind=engine)

    SessionLocal = get_session_local()
    db = SessionLocal()
    try:
        seed_initial_admins_and_settings(db)
        parsed = parse_catalog_pdf(str(args.pdf))
        if not parsed:
            raise RuntimeError("No catalog items were parsed from the PDF.")
        summary = upsert_catalog_items(db, parsed)
        print(
            f"Catalog seed complete: parsed={summary['total_parsed']}, "
            f"inserted={summary['inserted']}, updated={summary['updated']} (default stock=0)"
        )
    finally:
        db.close()


if __name__ == "__main__":
    main()
