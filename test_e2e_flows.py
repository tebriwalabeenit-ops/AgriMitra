import base64
import os
import tempfile
import unittest

from app import create_app
from database.db import get_db_connection, query_db
from database.seed import seed_database


class AgriMitraEndToEndMarketplaceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmpdir = tempfile.TemporaryDirectory(prefix="agrimitra_e2e_")
        cls._db_path = os.path.join(cls._tmpdir.name, "e2e_agrimitra.db")
        cls._upload_dir = os.path.join(cls._tmpdir.name, "uploads")
        cls.app = create_app("testing")
        cls.app.config.update(
            {
                "DB_BACKEND": "sqlite",
                "SQLITE_DB_PATH": cls._db_path,
                "SECRET_KEY": "e2e-isolated-secret-key-not-used-in-production",
                "UPLOAD_FOLDER": cls._upload_dir,
            }
        )
        with cls.app.app_context():
            get_db_connection().close()
            seed_database(force=True)

    @classmethod
    def tearDownClass(cls):
        try:
            cls._tmpdir.cleanup()
        except Exception:
            pass

    def _new_user(self, phone, role, name, email):
        c = self.app.test_client()
        r = c.post(
            "/api/auth/register",
            json={
                "phone": phone,
                "password": "StrongE2EPassword!1",
                "full_name": name,
                "role": role,
                "email": email,
                "state": "Punjab",
                "district": "Ludhiana",
            },
        )
        self.assertEqual(r.status_code, 201, r.get_json())
        return c, r.get_json()["user"]

    def test_full_marketplace_supply_chain_journey(self):
        farmer, f_user = self._new_user("9700000001", "farmer", "Harpreet Farmer", "e2e_farmer@agrimitra.local")
        fpo, _ = self._new_user("9700000002", "fpo", "Doaba Kisan FPO", "e2e_fpo@agrimitra.local")
        wholesaler, _ = self._new_user("9700000003", "wholesaler", "Ludhiana Grain Traders", "e2e_whole@agrimitra.local")
        distributor, dist_user = self._new_user("9700000004", "distributor", "Punjab ColdChain Dist", "e2e_dist@agrimitra.local")
        delivery, _ = self._new_user("9700000005", "delivery_agent", "Gurpreet Logistics", "e2e_driver@agrimitra.local")
        buyer, buyer_user = self._new_user("9700000006", "buyer", "Meera Consumer", "e2e_buyer@agrimitra.local")

        # 1. Farmer publishes harvest lot and transport requirement
        prod = farmer.post(
            "/api/farmer/produce",
            json={
                "crop_name": "Kufri Pukhraj Potatoes",
                "variety": "Grade A",
                "quantity": 600,
                "unit": "kg",
                "expected_price": 24,
                "location": "Jalandhar Collection Hub",
            },
        )
        self.assertEqual(prod.status_code, 201)

        req = farmer.post(
            "/api/farmer/requirements",
            json={
                "crop_name": "Kufri Pukhraj Potatoes",
                "quantity": 600,
                "unit": "kg",
                "pickup_location": "Jalandhar Farm",
                "destination_location": "Doaba FPO Yard",
            },
        )
        self.assertEqual(req.status_code, 201)
        req_id = req.get_json()["requirement"]["id"]

        # 2. Delivery agent claims, streams valid GPS telemetry, and completes sequential lifecycle
        self.assertEqual(delivery.post(f"/api/delivery/requirements/{req_id}/accept").status_code, 200)
        self.assertEqual(
            delivery.post(
                "/api/delivery/location",
                json={"lat": 31.326, "lng": 75.5762, "speed_kmh": 44, "landmark": "NH-44 Outbound"},
            ).status_code,
            200,
        )
        route = delivery.get("/api/delivery/route")
        self.assertEqual(route.status_code, 200)
        self.assertTrue(route.get_json()["has_live_gps"])
        self.assertEqual(
            delivery.post(f"/api/delivery/requirements/{req_id}/status", json={"status": "in_transit"}).status_code,
            200,
        )
        self.assertEqual(
            delivery.post(f"/api/delivery/requirements/{req_id}/status", json={"status": "delivered"}).status_code,
            200,
        )

        # 3. FPO uploads verified PNG produce image and starts a live auction
        tiny_png = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4"
            b"\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        b64_img = "data:image/png;base64," + base64.b64encode(tiny_png).decode("ascii")
        auc = fpo.post(
            "/api/fpo/auctions",
            json={
                "product_name": "Kufri Pukhraj Potatoes",
                "category": "vegetables",
                "quantity": 600,
                "unit": "kg",
                "starting_price": 25.0,
                "min_increment": 1.0,
                "image_data": b64_img,
            },
        )
        self.assertEqual(auc.status_code, 201, auc.get_json())
        auc_obj = auc.get_json()["auction"]
        self.assertTrue(auc_obj["image_url"].startswith("assets/uploads/"))
        auc_id = auc_obj["id"]

        # 4. Wholesaler & Distributor place competing live bids; FPO closes auction
        self.assertEqual(wholesaler.post(f"/api/auctions/{auc_id}/bids", json={"bid_amount": 27.0}).status_code, 200)
        self.assertEqual(distributor.post(f"/api/auctions/{auc_id}/bids", json={"bid_amount": 30.0}).status_code, 200)

        close_res = fpo.post(f"/api/fpo/auctions/{auc_id}/close")
        self.assertEqual(close_res.status_code, 200)
        with self.app.app_context():
            settlement = query_db("SELECT * FROM orders WHERE auction_id = %s", (auc_id,), one=True)
            self.assertIsNotNone(settlement)
            self.assertEqual(settlement["user_id"], dist_user["id"])
            self.assertEqual(settlement["status"], "pending_payment")
            self.assertEqual(settlement["payment_status"], "awaiting_payment")
            self.assertAlmostEqual(float(settlement["total_amount"]), 18000.0)

        # 5. Settlement remains honestly pending_payment / awaiting_payment when no real payment gateway is configured;
        # spoofed frontend gateway_verified flag must be rejected (501)
        spoof_pay = distributor.post(
            f"/api/orders/{settlement['id']}/payment-confirm",
            json={"gateway_verified": True, "payment_reference": "NEFT-990011"},
        )
        self.assertEqual(spoof_pay.status_code, 501)
        with self.app.app_context():
            still_pending = query_db("SELECT status, payment_status FROM orders WHERE id = %s", (settlement["id"],), one=True)
            self.assertEqual(still_pending["status"], "pending_payment")
            self.assertEqual(still_pending["payment_status"], "awaiting_payment")

        # 6. Buyer purchases canonical storefront item; farmer receives notification (user-scoped)
        order_res = buyer.post(
            "/api/orders",
            headers={"Idempotency-Key": "e2e-buyer-001"},
            json={
                "items": [{"name": "Fresh Potatoes (Kufri Pukhraj)", "qty": 4}],
                "delivery_address": "12 Sarabha Nagar, Ludhiana",
            },
        )
        self.assertEqual(order_res.status_code, 201)
        buyer_ord = order_res.get_json()["order"]
        self.assertEqual(buyer_ord["payment_status"], "awaiting_payment")
        with self.app.app_context():
            buyer_ord_db = query_db("SELECT user_id FROM orders WHERE id = %s", (buyer_ord["id"],), one=True)
            self.assertEqual(buyer_ord_db["user_id"], buyer_user["id"])

        f_notifs = farmer.get("/api/notifications")
        self.assertEqual(f_notifs.status_code, 200)
        self.assertTrue(len(f_notifs.get_json()["notifications"]) >= 1)
        self.assertGreater(f_user["id"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
