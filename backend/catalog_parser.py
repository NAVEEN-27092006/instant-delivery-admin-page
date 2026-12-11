import io
import re
from typing import BinaryIO, Union
import pdfplumber

from backend.category_images import get_category_image_url

SKU_RE = re.compile(r"^[A-Z]{2,8}-\d{2,6}$")
CATEGORY_BANNER_RE = re.compile(r"^(.+?)\s*\(\d+\s*items\s*[•·\-]\s*(Fresh|Packaged)\)$", re.IGNORECASE)
SHELF_LIFE_RE = re.compile(r"^Shelf\s*life\s*:\s*(.+)$", re.IGNORECASE)

IGNORE_LINE_PREFIXES = (
    "ADMIN UPLOADABLE MASTER CATALOG",
    "QuickDash 400+ Products Master Catalog",
    "Default Stock:",
    "Page ",
)


def _normalize_space(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("\ufffd", "-")).strip()


def _cluster_words_into_lines(words: list[dict], y_tolerance: float = 3.5) -> list[list[dict]]:
    if not words:
        return []
    sorted_words = sorted(words, key=lambda w: (w["top"], w["x0"]))
    lines: list[list[dict]] = []
    current_line: list[dict] = [sorted_words[0]]
    current_top = sorted_words[0]["top"]

    for w in sorted_words[1:]:
        if abs(w["top"] - current_top) <= y_tolerance:
            current_line.append(w)
        else:
            lines.append(sorted(current_line, key=lambda item: item["x0"]))
            current_line = [w]
            current_top = w["top"]
    if current_line:
        lines.append(sorted(current_line, key=lambda item: item["x0"]))
    return lines


def _detect_column_bounds(lines: list[list[dict]]) -> tuple[list[float], int] | None:
    """Locate the table header row and compute 5 x-split boundaries for the 6 columns."""
    for idx, line in enumerate(lines):
        texts = [w["text"].strip() for w in line]
        joined = " ".join(texts)
        if "SKU" in texts and "Product" in joined and "Type" in texts and "Unit" in texts:
            x_name = next((w["x0"] for w in line if w["text"].strip().startswith("Product")), None)
            x_type = next((w["x0"] for w in line if w["text"].strip() == "Type"), None)
            x_unit = next((w["x0"] for w in line if w["text"].strip() == "Unit"), None)
            x_desc = next((w["x0"] for w in line if w["text"].strip().startswith("Description")), None)
            x_ing = next((w["x0"] for w in line if w["text"].strip().startswith("Ingredients")), None)
            if None not in (x_name, x_type, x_unit, x_desc, x_ing):
                # Use small left padding (-4pt) on each header's x0 so cell text aligns cleanly
                bounds = [x_name - 4, x_type - 4, x_unit - 4, x_desc - 4, x_ing - 4]
                return bounds, idx
    return None


def _slice_line_into_columns(line: list[dict], bounds: list[float]) -> list[str]:
    cols = [[], [], [], [], [], []]
    b0, b1, b2, b3, b4 = bounds
    for w in line:
        x = w["x0"]
        if x < b0:
            cols[0].append(w["text"])
        elif x < b1:
            cols[1].append(w["text"])
        elif x < b2:
            cols[2].append(w["text"])
        elif x < b3:
            cols[3].append(w["text"])
        elif x < b4:
            cols[4].append(w["text"])
        else:
            cols[5].append(w["text"])
    return [" ".join(c).strip() for c in cols]


def _finalize_item(raw: dict) -> dict | None:
    sku = _normalize_space(raw.get("sku", ""))
    name = _normalize_space(raw.get("name", ""))
    if not sku or not name:
        return None
    ptype_raw = _normalize_space(raw.get("product_type", "Packaged")).lower()
    product_type = "Fresh" if ptype_raw == "fresh" else "Packaged"
    unit = _normalize_space(raw.get("unit", "")) or "1 pc"
    description = _normalize_space(raw.get("description", ""))
    ing_or_shelf = _normalize_space(raw.get("ing_or_shelf", ""))
    category = _normalize_space(raw.get("category", "")) or "General"

    ingredients = None
    shelf_life = None
    if product_type == "Fresh":
        m = SHELF_LIFE_RE.match(ing_or_shelf)
        shelf_life = m.group(1).strip() if m else (ing_or_shelf or None)
    else:
        ingredients = ing_or_shelf or None

    return {
        "sku": sku,
        "name": name,
        "category": category,
        "product_type": product_type,
        "unit": unit,
        "description": description or None,
        "ingredients": ingredients,
        "shelf_life": shelf_life,
        "image_url": get_category_image_url(category),
    }


def parse_catalog_pdf(source: Union[str, bytes, BinaryIO]) -> list[dict]:
    """
    Parse a QuickDash Master Catalog PDF using pdfplumber.
    Supports borderless tables (via header-anchored column slicing) and falls back
    to pdfplumber's bordered table extraction if needed.
    """
    if isinstance(source, bytes):
        pdf_input = io.BytesIO(source)
    else:
        pdf_input = source

    items: list[dict] = []
    seen_skus: set[str] = set()
    current_category = "General"
    last_bounds: list[float] | None = None

    with pdfplumber.open(pdf_input) as pdf:
        for page in pdf.pages:
            words = page.extract_words(keep_blank_chars=False, use_text_flow=False)
            lines = _cluster_words_into_lines(words)
            detected = _detect_column_bounds(lines)
            header_idx = -1
            if detected:
                last_bounds, header_idx = detected

            if not last_bounds:
                continue

            current_item: dict | None = None
            for idx, line in enumerate(lines):
                if idx <= header_idx:
                    continue

                full_line_text = _normalize_space(" ".join(w["text"] for w in line))
                if not full_line_text:
                    continue
                if any(full_line_text.startswith(prefix) for prefix in IGNORE_LINE_PREFIXES):
                    continue
                # Skip secondary header line wrap ("Life") right beneath "Ingredients / Shelf"
                if full_line_text == "Life" and idx == header_idx + 1:
                    continue

                cat_match = CATEGORY_BANNER_RE.match(full_line_text)
                if cat_match:
                    if current_item:
                        finalized = _finalize_item(current_item)
                        if finalized and finalized["sku"] not in seen_skus:
                            items.append(finalized)
                            seen_skus.add(finalized["sku"])
                        current_item = None
                    current_category = cat_match.group(1).strip()
                    continue

                cols = _slice_line_into_columns(line, last_bounds)
                col_sku = _normalize_space(cols[0])

                if SKU_RE.match(col_sku):
                    if current_item:
                        finalized = _finalize_item(current_item)
                        if finalized and finalized["sku"] not in seen_skus:
                            items.append(finalized)
                            seen_skus.add(finalized["sku"])
                    current_item = {
                        "sku": col_sku,
                        "name": cols[1],
                        "product_type": cols[2] or "Packaged",
                        "unit": cols[3],
                        "description": cols[4],
                        "ing_or_shelf": cols[5],
                        "category": current_category,
                    }
                elif current_item is not None:
                    # Continuation line of wrapped text in columns
                    if cols[1]:
                        current_item["name"] = f"{current_item['name']} {cols[1]}".strip()
                    if cols[2] and not current_item["product_type"]:
                        current_item["product_type"] = cols[2]
                    if cols[3]:
                        current_item["unit"] = f"{current_item['unit']} {cols[3]}".strip()
                    if cols[4]:
                        current_item["description"] = f"{current_item['description']} {cols[4]}".strip()
                    if cols[5]:
                        current_item["ing_or_shelf"] = f"{current_item['ing_or_shelf']} {cols[5]}".strip()

            if current_item:
                finalized = _finalize_item(current_item)
                if finalized and finalized["sku"] not in seen_skus:
                    items.append(finalized)
                    seen_skus.add(finalized["sku"])

    if not items:
        # Fallback for bordered vendor catalog PDFs
        if isinstance(source, bytes):
            pdf_input = io.BytesIO(source)
        current_category = "General"
        with pdfplumber.open(pdf_input) as pdf:
            for page in pdf.pages:
                for table in page.extract_tables() or []:
                    for row in table:
                        cells = [_normalize_space(c or "") for c in row]
                        if not any(cells):
                            continue
                        first = cells[0]
                        if first.upper() == "SKU":
                            continue
                        cat_match = CATEGORY_BANNER_RE.match(first)
                        if cat_match:
                            current_category = cat_match.group(1).strip()
                            continue
                        if SKU_RE.match(first) and len(cells) >= 2:
                            raw = {
                                "sku": first,
                                "name": cells[1] if len(cells) > 1 else "",
                                "product_type": cells[2] if len(cells) > 2 else "Packaged",
                                "unit": cells[3] if len(cells) > 3 else "1 pc",
                                "description": cells[4] if len(cells) > 4 else "",
                                "ing_or_shelf": cells[5] if len(cells) > 5 else "",
                                "category": current_category,
                            }
                            finalized = _finalize_item(raw)
                            if finalized and finalized["sku"] not in seen_skus:
                                items.append(finalized)
                                seen_skus.add(finalized["sku"])

    return items
