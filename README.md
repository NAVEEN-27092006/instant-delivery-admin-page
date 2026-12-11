# QuickDash Instant Delivery Platform (Phase 1)

Clean FastAPI + Remote Cloud MySQL backend with separate Customer (`customer_site/`) and 4-role Admin (`admin_site/`) Tailwind CSS frontends.

## Project Structure

- `backend/` — FastAPI application, SQLAlchemy + PyMySQL models, RBAC auth, PDF catalog parser (`pdfplumber`)
- `backend/seed_catalog.py` — Parses `docs/master_catalog_400_products.pdf` into Remote MySQL `products` with `stock = 0`
- `customer_site/index.html` — Customer storefront (Phone + OTP login, GPS/manual address, catalog, cart & bill summary, UPI/COD checkout, live tracking + pre-dispatch cancel)
- `admin_site/index.html` — 4-Role Operations Portal (`ADM-SUPER-01`, `ADM-STORE-01`, `ADM-FLEET-01`, `ADM-FIN-01`)
- `.env.example` — Environment template (no hardcoded localhost DB URLs)
- `requirements.txt` — Python dependencies

## Setup & Run

1. **Install dependencies**
   ```powershell
   python -m venv .venv
   .venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

2. **Configure `.env`**
   ```powershell
   Copy-Item .env.example .env
   ```
   Edit `.env` and set `DATABASE_URL` to your Remote Cloud MySQL connection string:
   ```env
   DATABASE_URL=mysql+pymysql://USER:PASSWORD@REMOTE_MYSQL_HOST:3306/quickdash
   ```

3. **Seed the 400+ Master Catalog** (place `master_catalog_400_products.pdf` in `docs/`)
   ```powershell
   python -m backend.seed_catalog
   ```
   *(Or upload the PDF directly inside the Admin Portal -> Inventory -> Upload Catalog PDF.)*

4. **Start Backend API** (auto-seeds ONLY the 4 role-based Admin accounts and default delivery config — zero fake orders, customers, riders, or finance rows)
   ```powershell
   uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
   ```

5. **Serve Customer & Admin Frontends** (in separate terminals)
   ```powershell
   # Customer Website
   python -m http.server 5500 -d customer_site

   # Admin Website
   python -m http.server 5501 -d admin_site
   ```
   - Customer URL: `http://127.0.0.1:5500`
   - Admin URL: `http://127.0.0.1:5501`

## Admin Credentials (Seeded)

| Role | Admin ID | Password |
| :--- | :--- | :--- |
| Super Admin | `ADM-SUPER-01` | `Quick@Super2026` |
| Store Admin | `ADM-STORE-01` | `Store@Hub2026` |
| Fleet Admin | `ADM-FLEET-01` | `Fleet@Ops2026` |
| Finance Admin | `ADM-FIN-01` | `Fin@Payout2026` |
