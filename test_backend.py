import hashlib
import hmac
import json
import os
import tempfile
import threading
import unittest
from datetime import datetime, timedelta

from app import create_app
from config import get_config
from database.db import execute_db, get_db_connection, query_db
from database.seed import seed_database
from services.auction_service import finalize_auction
from services.broadcaster import broadcaster


class IsolatedTempDBMixin:
    @classmethod
    def setup_isolated_app(cls):
        cls._tmpdir = tempfile.TemporaryDirectory(prefix="agrimitra_test_")
        cls._db_path = os.path.join(cls._tmpdir.name, "test_agrimitra.db")
        cls.app = create_app("testing")
        cls.app.config.update(
            {
                "DB_BACKEND": "sqlite",
                "SQLITE_DB_PATH": cls._db_path,
                "SECRET_KEY": "test-suite-isolated-secret-key-not-for-prod",
                "UPLOAD_FOLDER": os.path.join(cls._tmpdir.name, "uploads"),
            }
        )
        with cls.app.app_context():
            get_db_connection().close()
            seed_database(force=True)
            future_end = (datetime.now() + timedelta(hours=12)).strftime("%Y-%m-%d %H:%M:%S")
            execute_db("UPDATE auctions SET status = 'active', end_time = %s WHERE id = 1", (future_end,))

    @classmethod
    def teardown_isolated_app(cls):
        try:
            cls._tmpdir.cleanup()
        except Exception:
            pass

    def register_and_login(self, phone, role, name, password="StrongPass123!", email=None, **extra):
        client = self.app.test_client()
        payload = {
            "phone": phone,
            "password": password,
            "full_name": name,
            "role": role,
            "state": "Punjab",
            "district": "Ludhiana",
        }
        if email:
            payload["email"] = email
        payload.update(extra)
        reg = client.post("/api/auth/register", json=payload)
        return client, reg


class AuthAndSecurityTests(unittest.TestCase, IsolatedTempDBMixin):
    @classmethod
    def setUpClass(cls):
        cls.setup_isolated_app()

    @classmethod
    def tearDownClass(cls):
        cls.teardown_isolated_app()

    def setUp(self):
        self.client = self.app.test_client()

    def test_01_production_config_requires_strong_secret(self):
        orig_secret = os.environ.get("SECRET_KEY")
        orig_backend = os.environ.get("DB_BACKEND")
        try:
            os.environ["SECRET_KEY"] = "changeme"
            os.environ["DB_BACKEND"] = "sqlite"
            with self.assertRaises(RuntimeError):
                get_config("production")

            os.environ["SECRET_KEY"] = "a" * 40
            cfg_ok = get_config("production")
            cfg_ok.validate()
        finally:
            if orig_secret is None:
                os.environ.pop("SECRET_KEY", None)
            else:
                os.environ["SECRET_KEY"] = orig_secret
            if orig_backend is None:
                os.environ.pop("DB_BACKEND", None)
            else:
                os.environ["DB_BACKEND"] = orig_backend

    def test_02_register_all_six_roles(self):
        roles = [
            ("farmer", "9100000001", "Farmer One", "farmers"),
            ("fpo", "9100000002", "FPO One", "fpos"),
            ("buyer", "9100000003", "Buyer One", "buyers"),
            ("wholesaler", "9100000004", "Wholesaler One", "wholesalers"),
            ("distributor", "9100000005", "Distributor One", "distributors"),
            ("delivery_agent", "9100000006", "Delivery One", "delivery_agents"),
        ]
        with self.app.app_context():
            for role, phone, name, table in roles:
                _, res = self.register_and_login(phone, role, name, email=f"{role}@test.local")
                self.assertEqual(res.status_code, 201, res.get_json())
                data = res.get_json()
                self.assertTrue(data["success"])
                self.assertEqual(data["user"]["role"], role)

                row = query_db("SELECT id, password_hash, role FROM users WHERE phone = %s", (phone,), one=True)
                self.assertIsNotNone(row)
                self.assertNotEqual(row["password_hash"], "StrongPass123!")
                prof = query_db(f"SELECT id FROM {table} WHERE user_id = %s", (row["id"],), one=True)
                self.assertIsNotNone(prof, f"Missing profile row in {table}")

    def test_03_negative_auth_and_session_lifecycle(self):
        # Duplicate phone
        _, dup = self.register_and_login("9100000001", "farmer", "Dup Farmer")
        self.assertEqual(dup.status_code, 409)

        # Duplicate email
        _, dup_email = self.register_and_login("9100000099", "farmer", "Dup Email", email="farmer@test.local")
        self.assertEqual(dup_email.status_code, 409)

        # Short password / invalid phone / invalid role
        _, bad_pwd = self.register_and_login("9100000088", "farmer", "Weak", password="123")
        self.assertEqual(bad_pwd.status_code, 400)
        _, bad_phone = self.register_and_login("12345", "farmer", "BadPhone")
        self.assertEqual(bad_phone.status_code, 400)
        _, bad_role = self.register_and_login("9100000089", "admin", "BadRole")
        self.assertEqual(bad_role.status_code, 400)

        # Wrong password & unknown phone
        bad_login = self.client.post("/api/auth/login", json={"phone": "9100000001", "password": "WrongPassword"})
        self.assertEqual(bad_login.status_code, 401)
        unknown_login = self.client.post("/api/auth/login", json={"phone": "9999999999", "password": "StrongPass123!"})
        self.assertEqual(unknown_login.status_code, 401)

        # Role mismatch on login
        mismatch = self.client.post(
            "/api/auth/login",
            json={"phone": "9100000001", "password": "StrongPass123!", "role": "buyer"},
        )
        self.assertEqual(mismatch.status_code, 403)

        # Login with email & verify /api/auth/me + change-password + POST logout
        ok = self.client.post("/api/auth/login", json={"phone": "buyer@test.local", "password": "StrongPass123!"})
        self.assertEqual(ok.status_code, 200)
        me = self.client.get("/api/auth/me")
        self.assertTrue(me.get_json()["authenticated"])
        self.assertEqual(me.get_json()["user"]["role"], "buyer")

        chg_bad = self.client.post(
            "/api/auth/change-password",
            json={"current_password": "wrong", "new_password": "NewStrongPass!1"},
        )
        self.assertEqual(chg_bad.status_code, 401)

        chg_ok = self.client.post(
            "/api/auth/change-password",
            json={"current_password": "StrongPass123!", "new_password": "NewStrongPass!1"},
        )
        self.assertEqual(chg_ok.status_code, 200)

        logout = self.client.post("/api/auth/logout")
        self.assertEqual(logout.status_code, 200)
        me_after = self.client.get("/api/auth/me")
        self.assertFalse(me_after.get_json()["authenticated"])

    def test_04_unauthenticated_endpoints_blocked(self):
        anon = self.app.test_client()
        protected = [
            ("GET", "/api/farmer/produce"),
            ("POST", "/api/farmer/produce"),
            ("GET", "/api/farmer/requirements"),
            ("POST", "/api/fpo/auctions"),
            ("GET", "/api/fpo/auctions"),
            ("POST", "/api/auctions/1/bids"),
            ("GET", "/api/delivery/requirements"),
            ("POST", "/api/delivery/requirements/1/accept"),
            ("POST", "/api/delivery/location"),
            ("GET", "/api/delivery/route"),
            ("GET", "/api/orders"),
            ("POST", "/api/orders"),
            ("GET", "/api/notifications"),
        ]
        for method, path in protected:
            resp = getattr(anon, method.lower())(path, json={})
            self.assertEqual(resp.status_code, 401, f"{method} {path} returned {resp.status_code}")

    def test_05_system_security_404_headers_cors_env(self):
        # Genuine 404s (no SPA index fallback)
        r_missing_page = self.client.get("/this-route-does-not-exist.html")
        self.assertEqual(r_missing_page.status_code, 404)
        r_missing_api = self.client.get("/api/nonexistent-endpoint")
        self.assertEqual(r_missing_api.status_code, 404)

        # Sensitive files unreachable over HTTP
        for sensitive in ["/.env", "/.env.example", "/config.py", "/database/agrimitra.db", "/app.py", "/routes/auth.py"]:
            r = self.client.get(sensitive)
            self.assertEqual(r.status_code, 404, f"Sensitive path exposed: {sensitive}")

        # Health check clean & non-leaking
        h = self.client.get("/api/health")
        self.assertEqual(h.status_code, 200)
        h_json = h.get_json()
        self.assertEqual(h_json["status"], "online")
        self.assertNotIn("secret", json.dumps(h_json).lower())
        self.assertNotIn("password", json.dumps(h_json).lower())
        self.assertEqual(h.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(h.headers.get("X-Frame-Options"), "SAMEORIGIN")
        self.assertIn("no-store", h.headers.get("Cache-Control", ""))

        # Strict CORS blocks untrusted origins
        evil = self.client.get("/api/health", headers={"Origin": "https://evil.attacker"})
        self.assertIsNone(evil.headers.get("Access-Control-Allow-Origin"))


class FarmerAndFpoPortalTests(unittest.TestCase, IsolatedTempDBMixin):
    @classmethod
    def setUpClass(cls):
        cls.setup_isolated_app()

    @classmethod
    def tearDownClass(cls):
        cls.teardown_isolated_app()

    def test_01_farmer_produce_requirements_and_ownership(self):
        c1, _ = self.register_and_login("9200000001", "farmer", "Farmer A")
        c2, _ = self.register_and_login("9200000002", "farmer", "Farmer B")
        cb, _ = self.register_and_login("9200000003", "buyer", "Buyer Role")

        # Role enforcement
        self.assertEqual(cb.post("/api/farmer/produce", json={"crop_name": "Wheat"}).status_code, 403)

        # Create & retrieve produce
        p_res = c1.post(
            "/api/farmer/produce",
            json={
                "crop_name": "Basmati Paddy",
                "variety": "1121",
                "quantity": 120,
                "unit": "Quintals",
                "expected_price": 3200,
                "location": "Karnal",
            },
        )
        self.assertEqual(p_res.status_code, 201)
        produce_id = p_res.get_json()["produce"]["id"]

        # Negative validation
        self.assertEqual(
            c1.post("/api/farmer/produce", json={"crop_name": "Bad", "quantity": -5, "expected_price": 100}).status_code,
            400,
        )

        # Ownership enforcement on mark-sold
        self.assertEqual(c2.post(f"/api/farmer/produce/{produce_id}/sold").status_code, 403)
        self.assertEqual(c1.post(f"/api/farmer/produce/{produce_id}/sold").status_code, 200)

        # Create transport requirement
        req_res = c1.post(
            "/api/farmer/requirements",
            json={
                "crop_name": "Potatoes",
                "quantity": 500,
                "unit": "kg",
                "pickup_location": "Jalandhar",
                "destination_location": "Delhi Azadpur",
            },
        )
        self.assertEqual(req_res.status_code, 201)
        self.assertEqual(c1.get("/api/farmer/requirements").status_code, 200)

    def test_02_fpo_auctions_validation_ownership_and_upload_check(self):
        f1, _ = self.register_and_login("9200000011", "fpo", "FPO Owner A")
        f2, _ = self.register_and_login("9200000012", "fpo", "FPO Owner B")

        # Invalid negative price rejected
        bad = f1.post(
            "/api/fpo/auctions",
            json={"product_name": "Onions", "quantity": 100, "starting_price": -10},
        )
        self.assertEqual(bad.status_code, 400)

        # Malicious non-image data payload rejected
        spoof = f1.post(
            "/api/fpo/auctions",
            json={
                "product_name": "Onions",
                "quantity": 100,
                "starting_price": 25,
                "image_data": "data:image/png;base64,not-valid-image-bytes",
            },
        )
        self.assertEqual(spoof.status_code, 400)

        # Valid auction
        ok = f1.post(
            "/api/fpo/auctions",
            json={
                "product_name": "Nashik Red Onions",
                "quantity": 500,
                "unit": "kg",
                "starting_price": 30,
                "min_increment": 1.0,
            },
        )
        self.assertEqual(ok.status_code, 201)
        auc_id = ok.get_json()["auction"]["id"]

        # Ownership enforcement for second FPO
        self.assertEqual(f2.post(f"/api/fpo/auctions/{auc_id}/close").status_code, 403)

        # Owner closes cleanly
        closed = f1.post(f"/api/fpo/auctions/{auc_id}/close")
        self.assertEqual(closed.status_code, 200)
        self.assertTrue(closed.get_json()["success"])
        with self.app.app_context():
            row = query_db("SELECT status FROM auctions WHERE id = %s", (auc_id,), one=True)
            self.assertEqual(row["status"], "ended")


class BiddingConcurrencyAndBroadcasterTests(unittest.TestCase, IsolatedTempDBMixin):
    @classmethod
    def setUpClass(cls):
        cls.setup_isolated_app()

    @classmethod
    def tearDownClass(cls):
        cls.teardown_isolated_app()

    def test_01_bidding_rules_min_increment_expired_and_role_block(self):
        fpo, _ = self.register_and_login("9300000001", "fpo", "Bidding FPO")
        d1, _ = self.register_and_login("9300000002", "distributor", "Bidder Dist 1")
        w1, _ = self.register_and_login("9300000003", "wholesaler", "Bidder Whole 1")
        frm, _ = self.register_and_login("9300000004", "farmer", "Blocked Farmer")

        auc_res = fpo.post(
            "/api/fpo/auctions",
            json={"product_name": "Sharbati Wheat", "quantity": 1000, "starting_price": 40.0, "min_increment": 2.0},
        )
        self.assertEqual(auc_res.status_code, 201)
        auc_id = auc_res.get_json()["auction"]["id"]

        # Role block
        self.assertEqual(frm.post(f"/api/auctions/{auc_id}/bids", json={"bid_amount": 45.0}).status_code, 403)

        # Below minimum increment (first bid must >= starting_price or >= highest+inc once placed)
        self.assertEqual(d1.post(f"/api/auctions/{auc_id}/bids", json={"bid_amount": 35.0}).status_code, 400)

        # First valid bid
        b1 = d1.post(f"/api/auctions/{auc_id}/bids", json={"bid_amount": 42.0})
        self.assertEqual(b1.status_code, 200)

        # Lower & insufficient increment bids rejected
        self.assertEqual(w1.post(f"/api/auctions/{auc_id}/bids", json={"bid_amount": 41.0}).status_code, 400)
        self.assertEqual(w1.post(f"/api/auctions/{auc_id}/bids", json={"bid_amount": 43.0}).status_code, 400)

        # Wholesaler valid outbid succeeds and resolves distinct bidder tag
        b2 = w1.post(f"/api/auctions/{auc_id}/bids", json={"bid_amount": 45.0})
        self.assertEqual(b2.status_code, 200)
        self.assertEqual(b2.get_json()["data"]["current_highest_bid"], 45.0)

        # Finalize auction idempotently creates pending_payment settlement order
        with self.app.app_context():
            ok1, res1 = finalize_auction(auc_id)
            self.assertTrue(ok1)
            self.assertEqual(res1["winning_rate"], 45.0)
            ord_row = query_db("SELECT status, payment_status, total_amount FROM orders WHERE auction_id = %s", (auc_id,), one=True)
            self.assertIsNotNone(ord_row)
            self.assertEqual(ord_row["status"], "pending_payment")
            self.assertEqual(ord_row["payment_status"], "awaiting_payment")
            self.assertAlmostEqual(float(ord_row["total_amount"]), 45000.0)

            # Second finalize is idempotent (no duplicate order)
            ok2, _ = finalize_auction(auc_id)
            self.assertTrue(ok2)
            cnt = query_db("SELECT COUNT(*) AS cnt FROM orders WHERE auction_id = %s", (auc_id,), one=True)["cnt"]
            self.assertEqual(cnt, 1)

        # Bidding on closed auction rejected
        self.assertEqual(d1.post(f"/api/auctions/{auc_id}/bids", json={"bid_amount": 50.0}).status_code, 400)

    def test_02_concurrent_bidding_race_condition(self):
        fpo, _ = self.register_and_login("9300000011", "fpo", "Race FPO")
        d1, _ = self.register_and_login("9300000012", "distributor", "Race Bidder A")
        d2, _ = self.register_and_login("9300000013", "distributor", "Race Bidder B")

        auc_res = fpo.post(
            "/api/fpo/auctions",
            json={"product_name": "Concurrency Lot", "quantity": 500, "starting_price": 100.0, "min_increment": 5.0},
        )
        auc_id = auc_res.get_json()["auction"]["id"]

        # Pre-authenticate two separate cookie jars/clients for thread workers
        results = []
        lock = threading.Lock()

        def place(phone, amount):
            c = self.app.test_client()
            c.post("/api/auth/login", json={"phone": phone, "password": "StrongPass123!"})
            resp = c.post(f"/api/auctions/{auc_id}/bids", json={"bid_amount": amount})
            with lock:
                results.append((amount, resp.status_code))

        # 6 concurrent threads targeting overlapping amounts 105, 110, 115
        threads = [
            threading.Thread(target=place, args=("9300000012", 105.0)),
            threading.Thread(target=place, args=("9300000013", 105.0)),
            threading.Thread(target=place, args=("9300000012", 110.0)),
            threading.Thread(target=place, args=("9300000013", 110.0)),
            threading.Thread(target=place, args=("9300000012", 115.0)),
            threading.Thread(target=place, args=("9300000013", 115.0)),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)

        # No 500 internal errors allowed; only 200 or 400
        for amt, code in results:
            self.assertIn(code, (200, 400), f"Unexpected status {code} on bid {amt}")

        with self.app.app_context():
            auc = query_db("SELECT current_highest_bid FROM auctions WHERE id = %s", (auc_id,), one=True)
            self.assertAlmostEqual(float(auc["current_highest_bid"]), 115.0)
            # No duplicate bid amount may win twice
            bids_115 = query_db("SELECT COUNT(*) AS cnt FROM bids WHERE auction_id = %s AND bid_amount = 115.0", (auc_id,), one=True)["cnt"]
            self.assertEqual(bids_115, 1)

    def test_03_broadcaster_fanout_and_bounded_queue(self):
        q = broadcaster.subscribe(auction_id=999)
        try:
            for seq in range(66):
                broadcaster.broadcast_bid(999, {"type": "new_bid", "seq": seq})
            self.assertEqual(q.qsize(), 64)
            first = json.loads(q.get_nowait())
            self.assertEqual(first["seq"], 2)
        finally:
            broadcaster.unsubscribe(999, q)


class DeliveryConcurrencyAndOrderSecurityTests(unittest.TestCase, IsolatedTempDBMixin):
    @classmethod
    def setUpClass(cls):
        cls.setup_isolated_app()

    @classmethod
    def tearDownClass(cls):
        cls.teardown_isolated_app()

    def test_01_delivery_atomic_claim_race_and_fsm(self):
        frm, _ = self.register_and_login("9400000001", "farmer", "Req Farmer")
        da1, _ = self.register_and_login("9400000002", "delivery_agent", "Agent Alpha")
        da2, _ = self.register_and_login("9400000003", "delivery_agent", "Agent Beta")

        req_res = frm.post(
            "/api/farmer/requirements",
            json={
                "crop_name": "Fresh Peas",
                "quantity": 300,
                "unit": "kg",
                "pickup_location": "Jalandhar",
                "destination_location": "Chandigarh",
            },
        )
        req_id = req_res.get_json()["requirement"]["id"]

        # Concurrent race between 4 threads trying to claim the same requirement
        claim_codes = []
        lock = threading.Lock()

        def try_claim(phone):
            c = self.app.test_client()
            c.post("/api/auth/login", json={"phone": phone, "password": "StrongPass123!"})
            r = c.post(f"/api/delivery/requirements/{req_id}/accept")
            with lock:
                claim_codes.append((phone, r.status_code))

        threads = [
            threading.Thread(target=try_claim, args=("9400000002",)),
            threading.Thread(target=try_claim, args=("9400000003",)),
            threading.Thread(target=try_claim, args=("9400000002",)),
            threading.Thread(target=try_claim, args=("9400000003",)),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)

        wins = [p for p, code in claim_codes if code == 200]
        conflicts = [p for p, code in claim_codes if code == 409]
        self.assertEqual(len(wins), 1, f"Expected exactly 1 winner, got {claim_codes}")
        self.assertEqual(len(conflicts), 3, f"Expected 3 conflicts, got {claim_codes}")

        winner_client = da1 if wins[0] == "9400000002" else da2
        loser_client = da2 if wins[0] == "9400000002" else da1

        # Loser cannot transition winner's requirement
        self.assertEqual(
            loser_client.post(f"/api/delivery/requirements/{req_id}/status", json={"status": "in_transit"}).status_code,
            403,
        )

        # Invalid jump accepted -> delivered rejected
        self.assertEqual(
            winner_client.post(f"/api/delivery/requirements/{req_id}/status", json={"status": "delivered"}).status_code,
            400,
        )

        # GPS validation rejects absurd coordinates / speed
        self.assertEqual(
            winner_client.post("/api/delivery/location", json={"lat": 199.0, "lng": 75.0, "speed_kmh": 40}).status_code,
            400,
        )
        self.assertEqual(
            winner_client.post(
                "/api/delivery/location",
                json={"lat": 31.25, "lng": 75.61, "speed_kmh": 48, "landmark": "Phagwara Highway"},
            ).status_code,
            200,
        )

        # Route reflects real DB telemetry & assignment
        route_res = winner_client.get("/api/delivery/route")
        self.assertEqual(route_res.status_code, 200)
        self.assertTrue(route_res.get_json()["has_live_gps"])

        # Valid FSM progression: accepted -> in_transit -> delivered
        self.assertEqual(
            winner_client.post(f"/api/delivery/requirements/{req_id}/status", json={"status": "in_transit"}).status_code,
            200,
        )
        self.assertEqual(
            winner_client.post(f"/api/delivery/requirements/{req_id}/status", json={"status": "delivered"}).status_code,
            200,
        )

    def test_02_orders_catalog_pricing_tampering_privacy_idempotency_and_payment(self):
        b1, _ = self.register_and_login("9500000001", "buyer", "Buyer Alpha")
        b2, _ = self.register_and_login("9500000002", "buyer", "Buyer Beta")

        # Tampered unit_price rejected
        tamper_price = b1.post(
            "/api/orders",
            json={
                "items": [{"name": "Desi Farm Tomatoes", "qty": 2, "unit_price": 1.0}],
                "delivery_address": "House 1, Model Town, Ludhiana",
            },
        )
        self.assertEqual(tamper_price.status_code, 400)

        # Tampered total_amount rejected
        tamper_total = b1.post(
            "/api/orders",
            json={
                "items": [{"name": "Desi Farm Tomatoes", "qty": 2}],
                "total_amount": 5.0,
                "delivery_address": "House 1, Model Town, Ludhiana",
            },
        )
        self.assertEqual(tamper_total.status_code, 400)

        # Unlisted fake item rejected
        unknown_item = b1.post(
            "/api/orders",
            json={
                "items": [{"name": "Nonexistent Moon Fruit", "qty": 1}],
                "delivery_address": "House 1, Model Town, Ludhiana",
            },
        )
        self.assertEqual(unknown_item.status_code, 400)

        # Valid order uses server catalog price -> status='pending_payment', payment_status='awaiting_payment'
        idem_headers = {"Idempotency-Key": "buyer-alpha-checkout-001"}
        ok1 = b1.post(
            "/api/orders",
            headers=idem_headers,
            json={
                "items": [{"name": "Desi Farm Tomatoes", "qty": 3}],
                "delivery_address": "House 1, Model Town, Ludhiana",
            },
        )
        self.assertEqual(ok1.status_code, 201, ok1.get_json())
        order_obj = ok1.get_json()["order"]
        self.assertEqual(order_obj["status"], "pending_payment")
        self.assertEqual(order_obj["payment_status"], "awaiting_payment")
        self.assertAlmostEqual(float(order_obj["total_amount"]), 120.0)
        order_id = order_obj["id"]

        # Same Idempotency-Key replays exact same order without inserting duplicate
        replay = b1.post(
            "/api/orders",
            headers=idem_headers,
            json={
                "items": [{"name": "Desi Farm Tomatoes", "qty": 3}],
                "delivery_address": "House 1, Model Town, Ludhiana",
            },
        )
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.get_json()["order"]["id"], order_id)

        # Immediate duplicate submission without idempotency key blocked with 409
        dup_rapid = b1.post(
            "/api/orders",
            json={
                "items": [{"name": "Desi Farm Tomatoes", "qty": 3}],
                "delivery_address": "House 1, Model Town, Ludhiana",
            },
        )
        self.assertEqual(dup_rapid.status_code, 409)

        # Privacy: Buyer Beta cannot inspect or confirm Buyer Alpha's order
        self.assertEqual(b2.get(f"/api/orders/{order_id}").status_code, 403)
        self.assertFalse(any(o["id"] == order_id for o in b2.get("/api/orders").get_json()["orders"]))

        # Without a real gateway secret configured, payment-confirm rejects spoofed client flags (501)
        unconfigured = b1.post(
            f"/api/orders/{order_id}/payment-confirm",
            json={"gateway_verified": True, "payment_reference": "SPOOFED-123"},
        )
        self.assertEqual(unconfigured.status_code, 501)
        self.assertEqual(b1.get(f"/api/orders/{order_id}").get_json()["order"]["payment_status"], "awaiting_payment")

        # When gateway webhook secret is configured, forged signature / client boolean is rejected (403),
        # cross-user signature rejected (403), and valid HMAC signature confirms cleanly (200)
        webhook_secret = "unit-test-gateway-webhook-secret"
        self.app.config["PAYMENT_WEBHOOK_SECRET"] = webhook_secret
        try:
            ref = "UPI-2026-VERIFIED"
            sig = hmac.new(webhook_secret.encode("utf-8"), f"{order_id}:{ref}".encode("utf-8"), hashlib.sha256).hexdigest()

            forged = b1.post(
                f"/api/orders/{order_id}/payment-confirm",
                headers={"X-AgriMitra-Gateway-Signature": "0" * 64},
                json={"gateway_verified": True, "payment_reference": ref},
            )
            self.assertEqual(forged.status_code, 403)

            cross_user = b2.post(
                f"/api/orders/{order_id}/payment-confirm",
                headers={"X-AgriMitra-Gateway-Signature": sig},
                json={"payment_reference": ref},
            )
            self.assertEqual(cross_user.status_code, 403)

            paid = b1.post(
                f"/api/orders/{order_id}/payment-confirm",
                headers={"X-AgriMitra-Gateway-Signature": sig},
                json={"payment_reference": ref},
            )
            self.assertEqual(paid.status_code, 200)
            self.assertEqual(paid.get_json()["order"]["payment_status"], "payment_confirmed")
            self.assertEqual(paid.get_json()["order"]["status"], "confirmed")
        finally:
            self.app.config.pop("PAYMENT_WEBHOOK_SECRET", None)

    def test_03_notifications_user_scoping(self):
        u1, _ = self.register_and_login("9600000001", "farmer", "Notif User 1")
        u2, _ = self.register_and_login("9600000002", "buyer", "Notif User 2")

        with self.app.app_context():
            usr1 = query_db("SELECT id FROM users WHERE phone = '9600000001'", one=True)
            usr2 = query_db("SELECT id FROM users WHERE phone = '9600000002'", one=True)
            n1_id = execute_db(
                "INSERT INTO notifications (user_id, title, message, type) VALUES (%s, %s, %s, %s)",
                (usr1["id"], "Private Notice", "For farmer 1 only", "info"),
            )
            execute_db(
                "INSERT INTO notifications (user_id, title, message, type) VALUES (%s, %s, %s, %s)",
                (usr2["id"], "Buyer Notice", "For buyer 2 only", "info"),
            )

        r1 = u1.get("/api/notifications")
        self.assertEqual(r1.status_code, 200)
        titles1 = [n["title"] for n in r1.get_json()["notifications"]]
        self.assertIn("Private Notice", titles1)
        self.assertNotIn("Buyer Notice", titles1)

        # Cross-user mark-read blocked
        self.assertEqual(u2.post(f"/api/notifications/{n1_id}/read").status_code, 403)
        self.assertEqual(u1.post(f"/api/notifications/{n1_id}/read").status_code, 200)


if __name__ == "__main__":
    unittest.main(verbosity=2)
