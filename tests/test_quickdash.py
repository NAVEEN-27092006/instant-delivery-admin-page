import os
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from fpdf import FPDF


def _build_sample_catalog_pdf(path: Path) -> None:
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 8, "QuickDash 400+ Products Master Catalog", ln=1)
    pdf.set_font("Helvetica", "B", 9)

    # Header columns at exact x positions matching QuickDash PDF layout
    y_hdr = pdf.get_y()
    cols = [(10, "SKU"), (32, "Product Name"), (75, "Type"), (95, "Unit"), (118, "Description"), (160, "Ingredients / Shelf Life")]
    for x, text in cols:
        pdf.set_xy(x, y_hdr)
        pdf.cell(35, 6, text)
    pdf.ln(8)

    # Category banner
    pdf.set_font("Helvetica", "B", 9)
    pdf.set_xy(10, pdf.get_y())
    pdf.cell(0, 6, "Fresh Vegetables (45 items - Fresh)", ln=1)

    pdf.set_font("Helvetica", "", 8)
    # Row 1: Fresh item with wrapped description
    y = pdf.get_y()
    pdf.set_xy(10, y); pdf.cell(20, 5, "QD-1001")
    pdf.set_xy(32, y); pdf.cell(40, 5, "Tomato (Country)")
    pdf.set_xy(75, y); pdf.cell(18, 5, "Fresh")
    pdf.set_xy(95, y); pdf.cell(20, 5, "500 g")
    pdf.set_xy(118, y); pdf.multi_cell(38, 4, "Firm juicy red country tomatoes")
    pdf.set_xy(160, y); pdf.cell(40, 5, "Shelf life: 3 days")
    pdf.set_y(max(pdf.get_y(), y + 10))

    # Category banner 2
    pdf.set_font("Helvetica", "B", 9)
    pdf.set_xy(10, pdf.get_y())
    pdf.cell(0, 6, "Dairy, Bread & Eggs (40 items - Packaged)", ln=1)

    pdf.set_font("Helvetica", "", 8)
    y = pdf.get_y()
    pdf.set_xy(10, y); pdf.cell(20, 5, "QD-1086")
    pdf.set_xy(32, y); pdf.cell(40, 5, "Full Cream Milk")
    pdf.set_xy(75, y); pdf.cell(18, 5, "Packaged")
    pdf.set_xy(95, y); pdf.cell(20, 5, "500 ml")
    pdf.set_xy(118, y); pdf.cell(38, 5, "Homogenized milk")
    pdf.set_xy(160, y); pdf.cell(40, 5, "Pasteurized cow milk")
    pdf.set_y(y + 8)

    pdf.output(str(path))


class QuickDashE2ETests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.TemporaryDirectory()
        db_file = Path(cls.tmpdir.name) / "test_quickdash.db"
        os.environ["DATABASE_URL"] = f"sqlite:///{db_file.as_posix()}"
        os.environ["DEV_OTP_MODE"] = "true"
        os.environ["SMS_API_KEY"] = ""

        from backend.database import reset_db_engine
        reset_db_engine()
        from backend.main import app

        cls.ctx = TestClient(app)
        cls.client = cls.ctx.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.ctx.__exit__(None, None, None)
        from backend.database import reset_db_engine
        reset_db_engine()
        cls.tmpdir.cleanup()

    def _admin_login(self, admin_id: str, password: str) -> str:
        res = self.client.post("/api/admin/auth/login", json={"admin_id": admin_id, "password": password})
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()["token"]

    def test_01_zero_fake_data_and_4_admins_seeded(self):
        super_tok = self._admin_login("ADM-SUPER-01", "Quick@Super2026")
        hdr = {"Authorization": f"Bearer {super_tok}"}

        admins = self.client.get("/api/admin/admins", headers=hdr).json()["admins"]
        self.assertEqual({a["admin_id"] for a in admins}, {"ADM-SUPER-01", "ADM-STORE-01", "ADM-FLEET-01", "ADM-FIN-01"})

        customers = self.client.get("/api/admin/customers", headers=hdr).json()["customers"]
        orders = self.client.get("/api/admin/orders", headers=hdr).json()["orders"]
        riders = self.client.get("/api/admin/riders", headers=hdr).json()["riders"]
        self.assertEqual(len(customers), 0)
        self.assertEqual(len(orders), 0)
        self.assertEqual(len(riders), 0)

    def test_02_rbac_isolation(self):
        store_tok = self._admin_login("ADM-STORE-01", "Store@Hub2026")
        fleet_tok = self._admin_login("ADM-FLEET-01", "Fleet@Ops2026")
        fin_tok = self._admin_login("ADM-FIN-01", "Fin@Payout2026")

        # Store admin cannot access customers, orders, finance
        self.assertEqual(self.client.get("/api/admin/customers", headers={"Authorization": f"Bearer {store_tok}"}).status_code, 403)
        self.assertEqual(self.client.get("/api/admin/orders", headers={"Authorization": f"Bearer {store_tok}"}).status_code, 403)
        self.assertEqual(self.client.get("/api/admin/finance/summary", headers={"Authorization": f"Bearer {store_tok}"}).status_code, 403)

        # Fleet admin cannot access products or finance
        self.assertEqual(self.client.get("/api/admin/products", headers={"Authorization": f"Bearer {fleet_tok}"}).status_code, 403)
        self.assertEqual(self.client.get("/api/admin/finance/summary", headers={"Authorization": f"Bearer {fleet_tok}"}).status_code, 403)

        # Finance admin cannot access products or customers
        self.assertEqual(self.client.get("/api/admin/products", headers={"Authorization": f"Bearer {fin_tok}"}).status_code, 403)
        self.assertEqual(self.client.get("/api/admin/customers", headers={"Authorization": f"Bearer {fin_tok}"}).status_code, 403)

    def test_03_pdf_catalog_upload_and_full_order_flow(self):
        store_tok = self._admin_login("ADM-STORE-01", "Store@Hub2026")
        fleet_tok = self._admin_login("ADM-FLEET-01", "Fleet@Ops2026")
        fin_tok = self._admin_login("ADM-FIN-01", "Fin@Payout2026")
        super_tok = self._admin_login("ADM-SUPER-01", "Quick@Super2026")

        pdf_path = Path(self.tmpdir.name) / "sample_catalog.pdf"
        _build_sample_catalog_pdf(pdf_path)

        with open(pdf_path, "rb") as f:
            up = self.client.post(
                "/api/admin/catalog/upload-pdf",
                headers={"Authorization": f"Bearer {store_tok}"},
                files={"file": ("sample_catalog.pdf", f, "application/pdf")},
            )
        self.assertEqual(up.status_code, 200, up.text)
        self.assertEqual(up.json()["inserted"], 2)

        prods = self.client.get("/api/admin/products", headers={"Authorization": f"Bearer {store_tok}"}).json()["items"]
        self.assertEqual(len(prods), 2)
        for p in prods:
            self.assertEqual(p["stock"], 0)

        tomato = next(p for p in prods if p["sku"] == "QD-1001")
        milk = next(p for p in prods if p["sku"] == "QD-1086")
        self.assertEqual(tomato["product_type"], "Fresh")
        self.assertEqual(tomato["shelf_life"], "3 days")
        self.assertEqual(milk["product_type"], "Packaged")

        # Store admin sets stock & price for tomato (stock=3 -> low stock)
        self.client.patch(
            f"/api/admin/products/{tomato['id']}",
            headers={"Authorization": f"Bearer {store_tok}"},
            json={"price": 40.0, "stock": 3},
        )

        # Customer catalog sorts in-stock first, out-of-stock last
        cat = self.client.get("/api/customer/catalog").json()["items"]
        self.assertEqual(cat[0]["sku"], "QD-1001")
        self.assertEqual(cat[1]["sku"], "QD-1086")

        # Customer OTP login
        otp_res = self.client.post("/api/customer/auth/request-otp", json={"phone": "9876543210"})
        self.assertEqual(otp_res.status_code, 200)
        dev_otp = otp_res.json()["dev_otp"]

        ver = self.client.post("/api/customer/auth/verify-otp", json={"phone": "9876543210", "code": dev_otp})
        self.assertEqual(ver.status_code, 200)
        self.assertTrue(ver.json()["needs_profile"])
        cust_tok = ver.json()["token"]
        cust_hdr = {"Authorization": f"Bearer {cust_tok}"}

        prof = self.client.put(
            "/api/customer/profile",
            headers=cust_hdr,
            json={"name": "Ravi Kumar", "address": "12 MG Road, Bengaluru", "latitude": 12.97, "longitude": 77.59},
        )
        self.assertEqual(prof.status_code, 200)
        self.assertFalse(prof.json()["needs_profile"])

        # Ordering more than stock fails atomically with 409
        bad_order = self.client.post(
            "/api/customer/orders",
            headers=cust_hdr,
            json={"payment_method": "COD", "items": [{"product_id": tomato["id"], "quantity": 4}]},
        )
        self.assertEqual(bad_order.status_code, 409)

        # Valid COD order of 2 tomatoes (subtotal = 80 < 199 => delivery fee 25 => total 105)
        ord_res = self.client.post(
            "/api/customer/orders",
            headers=cust_hdr,
            json={"payment_method": "COD", "items": [{"product_id": tomato["id"], "quantity": 2}]},
        )
        self.assertEqual(ord_res.status_code, 201, ord_res.text)
        order = ord_res.json()
        self.assertEqual(order["subtotal"], 80.0)
        self.assertEqual(order["delivery_fee"], 25.0)
        self.assertEqual(order["total_amount"], 105.0)

        # Verify stock deducted atomically to 1
        updated_cat = self.client.get("/api/customer/catalog").json()["items"]
        self.assertEqual(updated_cat[0]["stock"], 1)

        # Pre-dispatch cancel restores stock to 3
        can_res = self.client.post(f"/api/customer/orders/{order['id']}/cancel", headers=cust_hdr)
        self.assertEqual(can_res.status_code, 200)
        self.assertEqual(can_res.json()["status"], "CANCELLED")
        updated_cat2 = self.client.get("/api/customer/catalog").json()["items"]
        self.assertEqual(updated_cat2[0]["stock"], 3)

        # Place another COD order, onboard rider, assign, deliver, settle COD
        ord2 = self.client.post(
            "/api/customer/orders",
            headers=cust_hdr,
            json={"payment_method": "COD", "items": [{"product_id": tomato["id"], "quantity": 1}]},
        ).json()

        rider = self.client.post(
            "/api/admin/riders",
            headers={"Authorization": f"Bearer {fleet_tok}"},
            json={"rider_code": "RDR-01", "name": "Arun", "phone": "9998887776", "vehicle_number": "KA01AB1234"},
        ).json()

        self.client.patch(
            f"/api/admin/orders/{ord2['id']}/assign-rider",
            headers={"Authorization": f"Bearer {fleet_tok}"},
            json={"rider_id": rider["id"]},
        )
        self.client.patch(
            f"/api/admin/orders/{ord2['id']}/status",
            headers={"Authorization": f"Bearer {fleet_tok}"},
            json={"status": "DELIVERED"},
        )

        # Safe permanent delete of tomato preserves order_items snapshot!
        del_res = self.client.delete(
            f"/api/admin/products/{tomato['id']}",
            headers={"Authorization": f"Bearer {store_tok}"},
        )
        self.assertEqual(del_res.status_code, 200)
        my_ord = self.client.get(f"/api/customer/orders/{ord2['id']}", headers=cust_hdr).json()
        self.assertEqual(my_ord["items"][0]["name"], "Tomato (Country)")
        self.assertIsNone(my_ord["items"][0]["product_id"])

        # Finance COD settlement
        fin_sum = self.client.get("/api/admin/finance/summary", headers={"Authorization": f"Bearer {fin_tok}"}).json()
        self.assertEqual(fin_sum["cod_collected_unsettled"], 65.0)
        settle = self.client.post(
            f"/api/admin/finance/orders/{ord2['id']}/settle-cod",
            headers={"Authorization": f"Bearer {fin_tok}"},
        )
        self.assertEqual(settle.status_code, 200)
        self.assertEqual(settle.json()["payment_status"], "SETTLED")

        # Super Admin blocks customer -> customer API rejects
        cust_id = self.client.get("/api/admin/customers", headers={"Authorization": f"Bearer {super_tok}"}).json()["customers"][0]["id"]
        self.client.patch(
            f"/api/admin/customers/{cust_id}/block",
            headers={"Authorization": f"Bearer {super_tok}"},
            json={"is_blocked": True},
        )
        blocked_me = self.client.get("/api/customer/me", headers=cust_hdr)
        self.assertEqual(blocked_me.status_code, 403)


    def test_04_free_delivery_upi_refund_and_super_admin_controls(self):
        super_tok = self._admin_login("ADM-SUPER-01", "Quick@Super2026")
        super_hdr = {"Authorization": f"Bearer {super_tok}"}

        # Update delivery settings: base 30, free >= 100
        s_res = self.client.put(
            "/api/admin/settings/delivery",
            headers=super_hdr,
            json={"base_delivery_fee": 30.0, "free_delivery_threshold": 100.0},
        )
        self.assertEqual(s_res.status_code, 200)

        # Create a Packaged product with ingredients & expiry_date
        p_res = self.client.post(
            "/api/admin/products",
            headers=super_hdr,
            json={
                "sku": "QD-2001",
                "name": "Organic Honey",
                "category": "Instant & Packaged Foods",
                "product_type": "Packaged",
                "unit": "500 g",
                "price": 120.0,
                "stock": 5,
                "ingredients": "100% pure honey",
                "expiry_date": "2027-06-01",
            },
        )
        self.assertEqual(p_res.status_code, 201, p_res.text)
        prod = p_res.json()
        self.assertEqual(prod["ingredients"], "100% pure honey")
        self.assertEqual(prod["expiry_date"], "2027-06-01")
        self.assertIsNone(prod["shelf_life"])

        # Create a second customer and place UPI order >= 100 -> free delivery (0.0)
        otp_res = self.client.post("/api/customer/auth/request-otp", json={"phone": "9123456789"})
        ver = self.client.post("/api/customer/auth/verify-otp", json={"phone": "9123456789", "code": otp_res.json()["dev_otp"]})
        cust_hdr = {"Authorization": f"Bearer {ver.json()['token']}"}
        self.client.put("/api/customer/profile", headers=cust_hdr, json={"name": "Meera", "address": "42 Anna Nagar"})

        ord_upi = self.client.post(
            "/api/customer/orders",
            headers=cust_hdr,
            json={"payment_method": "UPI", "items": [{"product_id": prod["id"], "quantity": 1}]},
        )
        self.assertEqual(ord_upi.status_code, 201)
        data = ord_upi.json()
        self.assertEqual(data["delivery_fee"], 0.0)
        self.assertEqual(data["total_amount"], 120.0)
        self.assertEqual(data["payment_status"], "PAID")

        # Cancel UPI order -> REFUNDED
        can = self.client.post(f"/api/customer/orders/{data['id']}/cancel", headers=cust_hdr)
        self.assertEqual(can.status_code, 200)
        self.assertEqual(can.json()["payment_status"], "REFUNDED")

        # Create and disable a new Store Admin ID
        adm_res = self.client.post(
            "/api/admin/admins",
            headers=super_hdr,
            json={"admin_id": "ADM-STORE-02", "name": "Store Backup", "role": "store_admin", "password": "Backup@2026"},
        )
        self.assertEqual(adm_res.status_code, 201)
        new_adm_id = adm_res.json()["id"]
        self.client.patch(f"/api/admin/admins/{new_adm_id}", headers=super_hdr, json={"is_active": False})
        login_disabled = self.client.post("/api/admin/auth/login", json={"admin_id": "ADM-STORE-02", "password": "Backup@2026"})
        self.assertEqual(login_disabled.status_code, 403)


if __name__ == "__main__":
    unittest.main()
