import re
from pathlib import Path

STATIC_CATEGORIES_DIR = Path(__file__).resolve().parent / "static" / "categories"

CATEGORY_THEMES = {
    "fresh-vegetables": ("Fresh Vegetables", "#DCFCE7", "#166534", "VEG"),
    "fresh-fruits": ("Fresh Fruits", "#FFEDD5", "#9A3412", "FRT"),
    "dairy-bread-eggs": ("Dairy, Bread & Eggs", "#DBEAFE", "#1E40AF", "DRY"),
    "atta-rice-dal": ("Atta, Rice & Dal", "#FEF3C7", "#92400E", "GRN"),
    "cooking-oils-ghee": ("Cooking Oils & Ghee", "#FEF9C3", "#854D0E", "OIL"),
    "masala-spices-salt": ("Masala, Spices & Salt", "#FEE2E2", "#991B1B", "SPC"),
    "snacks-biscuits": ("Snacks & Biscuits", "#FCE7F3", "#9D174D", "SNK"),
    "beverages-tea-coffee": ("Beverages, Tea & Coffee", "#E0E7FF", "#3730A3", "BEV"),
    "instant-packaged-foods": ("Instant & Packaged Foods", "#F3E8FF", "#6B21A8", "PKG"),
    "home-personal-care": ("Home & Personal Care", "#CCFBF1", "#115E59", "HPC"),
    "general": ("QuickDash Item", "#F1F5F9", "#334155", "QD"),
}


def slugify_category(category: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (category or "").lower()).strip("-")
    if slug in CATEGORY_THEMES:
        return slug
    for key in CATEGORY_THEMES:
        if key != "general" and (key in slug or slug in key):
            return key
    return "general"


def get_category_image_url(category: str) -> str:
    slug = slugify_category(category)
    return f"/static/categories/{slug}.svg"


def ensure_category_svg_assets() -> None:
    STATIC_CATEGORIES_DIR.mkdir(parents=True, exist_ok=True)
    for slug, (label, bg, fg, badge) in CATEGORY_THEMES.items():
        svg_path = STATIC_CATEGORIES_DIR / f"{slug}.svg"
        if svg_path.exists():
            continue
        safe_label = label.replace("&", "&amp;")
        svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="320" height="220" viewBox="0 0 320 220">
  <rect width="320" height="220" rx="16" fill="{bg}"/>
  <circle cx="160" cy="86" r="40" fill="{fg}" fill-opacity="0.14"/>
  <text x="160" y="96" text-anchor="middle" font-family="Arial, sans-serif" font-size="24" font-weight="700" fill="{fg}">{badge}</text>
  <text x="160" y="158" text-anchor="middle" font-family="Arial, sans-serif" font-size="15" font-weight="600" fill="{fg}">{safe_label}</text>
</svg>
"""
        svg_path.write_text(svg, encoding="utf-8")
