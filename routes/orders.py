import hashlib
import hmac
import json
import logging
import math
import os
import random
import time
from flask import Blueprint, current_app, jsonify, request
from database.db import get_db_connection, query_db
from utils.auth import get_current_user, login_required, role_required

logger = logging.getLogger("agrimitra.orders")

orders_bp = Blueprint("orders", __name__, url_prefix="/api/orders")


def _get_role_profile_ids(user):
    uid = user["id"]
    role = user["role"]
    ids = {"buyer_id": None, "distributor_id": None, "fpo_id": None, "farmer_id": None}
    if role == "buyer":
        row = query_db("SELECT id, delivery_address FROM buyers WHERE user_id = %s", (uid,), one=True)
        if row:
            ids["buyer_id"] = row["id"]
            ids["default_address"] = row.get("delivery_address")
    elif role == "distributor":
        row = query_db("SELECT id FROM distributors WHERE user_id = %s", (uid,), one=True)
        if row:
            ids["distributor_id"] = row["id"]
    elif role == "wholesaler":
        row = query_db("SELECT id FROM wholesalers WHERE user_id = %s", (uid,), one=True)
        if row:
            ids["wholesaler_id"] = row["id"]
    elif role == "fpo":
        row = query_db("SELECT id FROM fpos WHERE user_id = %s", (uid,), one=True)
        if row:
            ids["fpo_id"] = row["id"]
    elif role == "farmer":
        row = query_db("SELECT id FROM farmers WHERE user_id = %s", (uid,), one=True)
        if row:
            ids["farmer_id"] = row["id"]
    return ids


def _lookup_trusted_item(cursor, raw_item):
    """
    Resolves item pricing exclusively from trusted database records (`buyer_catalog` or active `produce`).
    Never trusts client-supplied price or fallback amounts.
    """
    catalog_id = raw_item.get("catalog_id")
    sku = (raw_item.get("sku") or "").strip()
    produce_id = raw_item.get("produce_id")
    name = (raw_item.get("name") or raw_item.get("item_name") or raw_item.get("product_name") or "").strip()

    if produce_id is not None:
        try:
            pid = int(produce_id)
        except (ValueError, TypeError):
            return None
        cursor.execute(
            "SELECT id, crop_name AS product_name, expected_price AS price_per_unit, unit, quantity AS stock_qty, farmer_id FROM produce WHERE id = %s AND status = 'active'",
            (pid,),
        )
        row = cursor.fetchone()
        if row:
            return {"source": "produce", "produce_id": row["id"], "farmer_id": row["farmer_id"], **row}
        return None

    if catalog_id is not None:
        try:
            cid = int(catalog_id)
        except (ValueError, TypeError):
            return None
        cursor.execute(
            "SELECT id, sku, product_name, price_per_unit, unit, stock_qty FROM buyer_catalog WHERE id = %s AND status = 'active'",
            (cid,),
        )
        row = cursor.fetchone()
        if row:
            return {"source": "buyer_catalog", **row}
        return None

    if sku:
        cursor.execute(
            "SELECT id, sku, product_name, price_per_unit, unit, stock_qty FROM buyer_catalog WHERE sku = %s AND status = 'active'",
            (sku,),
        )
        row = cursor.fetchone()
        if row:
            return {"source": "buyer_catalog", **row}

    if name:
        cursor.execute(
            "SELECT id, sku, product_name, price_per_unit, unit, stock_qty FROM buyer_catalog WHERE LOWER(product_name) = LOWER(%s) AND status = 'active' LIMIT 1",
            (name,),
        )
        row = cursor.fetchone()
        if row:
            return {"source": "buyer_catalog", **row}

        cursor.execute(
            "SELECT id, crop_name AS product_name, expected_price AS price_per_unit, unit, quantity AS stock_qty, farmer_id FROM produce WHERE LOWER(crop_name) = LOWER(%s) AND status = 'active' LIMIT 1",
            (name,),
        )
        row = cursor.fetchone()
        if row:
            return {"source": "produce", "produce_id": row["id"], "farmer_id": row["farmer_id"], **row}

    return None


@orders_bp.route("", methods=["GET"])
@login_required
def get_orders():
    """Retrieve orders scoped strictly to the authenticated user."""
    user = get_current_user()
    ids = _get_role_profile_ids(user)
    uid = user["id"]

    if user["role"] == "buyer" and ids.get("buyer_id"):
        orders = query_db(
            """
            SELECT id, order_code, product_name, quantity, unit, price_per_unit, total_amount,
                   status, payment_status, delivery_address, items_json, created_at
            FROM orders
            WHERE user_id = %s OR buyer_id = %s
            ORDER BY created_at DESC, id DESC
            """,
            (uid, ids["buyer_id"]),
        )
    elif user["role"] == "distributor" and ids.get("distributor_id"):
        orders = query_db(
            """
            SELECT id, order_code, product_name, quantity, unit, price_per_unit, total_amount,
                   status, payment_status, delivery_address, items_json, created_at
            FROM orders
            WHERE user_id = %s OR distributor_id = %s
            ORDER BY created_at DESC, id DESC
            """,
            (uid, ids["distributor_id"]),
        )
    elif user["role"] == "fpo" and ids.get("fpo_id"):
        orders = query_db(
            """
            SELECT id, order_code, product_name, quantity, unit, price_per_unit, total_amount,
                   status, payment_status, delivery_address, items_json, created_at
            FROM orders
            WHERE fpo_id = %s
            ORDER BY created_at DESC, id DESC
            """,
            (ids["fpo_id"],),
        )
    elif user["role"] == "farmer" and ids.get("farmer_id"):
        orders = query_db(
            """
            SELECT id, order_code, product_name, quantity, unit, price_per_unit, total_amount,
                   status, payment_status, delivery_address, items_json, created_at
            FROM orders
            WHERE farmer_id = %s
            ORDER BY created_at DESC, id DESC
            """,
            (ids["farmer_id"],),
        )
    else:
        orders = query_db(
            """
            SELECT id, order_code, product_name, quantity, unit, price_per_unit, total_amount,
                   status, payment_status, delivery_address, items_json, created_at
            FROM orders
            WHERE user_id = %s
            ORDER BY created_at DESC, id DESC
            """,
            (uid,),
        )

    parsed_orders = []
    for o in orders:
        ord_dict = dict(o)
        ord_dict["quantity"] = float(ord_dict["quantity"])
        ord_dict["price_per_unit"] = float(ord_dict["price_per_unit"])
        ord_dict["total_amount"] = float(ord_dict["total_amount"])
        try:
            ord_dict["items"] = json.loads(ord_dict.get("items_json") or "[]")
        except Exception:
            ord_dict["items"] = []
        parsed_orders.append(ord_dict)

    return jsonify({"success": True, "orders": parsed_orders})


@orders_bp.route("/<int:order_id>", methods=["GET"])
@login_required
def get_order_detail(order_id):
    user = get_current_user()
    ids = _get_role_profile_ids(user)
    order = query_db("SELECT * FROM orders WHERE id = %s", (order_id,), one=True)
    if not order:
        return jsonify({"success": False, "message": "Order not found."}), 404

    owns_order = (
        order.get("user_id") == user["id"]
        or (ids.get("buyer_id") and order.get("buyer_id") == ids["buyer_id"])
        or (ids.get("distributor_id") and order.get("distributor_id") == ids["distributor_id"])
        or (ids.get("fpo_id") and order.get("fpo_id") == ids["fpo_id"])
        or (ids.get("farmer_id") and order.get("farmer_id") == ids["farmer_id"])
    )
    if not owns_order:
        return jsonify({"success": False, "message": "Access denied."}), 403

    order["quantity"] = float(order["quantity"])
    order["price_per_unit"] = float(order["price_per_unit"])
    order["total_amount"] = float(order["total_amount"])
    return jsonify({"success": True, "order": order})


@orders_bp.route("", methods=["POST"])
@role_required(["buyer", "wholesaler", "distributor"])
def create_order():
    """
    Creates an order from authenticated cart checkout or direct catalog purchase.
    Strictly derives pricing from database records and records `payment_status='awaiting_payment'`.
    """
    user = get_current_user()
    ids = _get_role_profile_ids(user)
    data = request.get_json(silent=True) or request.form

    idempotency_key = (
        request.headers.get("Idempotency-Key")
        or data.get("idempotency_key")
        or ""
    ).strip() or None

    raw_items = data.get("items")
    if isinstance(raw_items, str):
        try:
            raw_items = json.loads(raw_items)
        except Exception:
            return jsonify({"success": False, "message": "Invalid items JSON format."}), 400

    if not raw_items:
        single_name = (data.get("product_name") or data.get("item_name") or "").strip()
        single_qty = data.get("quantity")
        if single_name or data.get("produce_id") or data.get("catalog_id") or data.get("sku"):
            raw_items = [
                {
                    "catalog_id": data.get("catalog_id"),
                    "sku": data.get("sku"),
                    "produce_id": data.get("produce_id"),
                    "name": single_name,
                    "qty": single_qty,
                    "price": data.get("price_per_unit") or data.get("unit_price"),
                }
            ]
        else:
            return jsonify({"success": False, "message": "Order must contain at least one verified produce item."}), 400

    if not isinstance(raw_items, list) or len(raw_items) == 0:
        return jsonify({"success": False, "message": "Order items must be a non-empty list."}), 400

    delivery_address = (data.get("delivery_address") or ids.get("default_address") or "").strip()
    if len(delivery_address) < 5:
        return jsonify({"success": False, "message": "A valid delivery address (min 5 characters) is required."}), 400

    conn = get_db_connection()
    try:
        conn.begin_write()
        with conn.cursor() as cursor:
            if idempotency_key:
                cursor.execute(
                    "SELECT * FROM orders WHERE idempotency_key = %s AND user_id = %s",
                    (idempotency_key, user["id"]),
                )
                dup = cursor.fetchone()
                if dup:
                    conn.rollback()
                    return (
                        jsonify(
                            {
                                "success": True,
                                "duplicate_prevented": True,
                                "message": f"Order #{dup['order_code']} already recorded.",
                                "order": {
                                    "id": dup["id"],
                                    "order_code": dup["order_code"],
                                    "product_name": dup["product_name"],
                                    "quantity": float(dup["quantity"]),
                                    "unit": dup["unit"],
                                    "price_per_unit": float(dup["price_per_unit"]),
                                    "total_amount": float(dup["total_amount"]),
                                    "status": dup["status"],
                                    "payment_status": dup["payment_status"],
                                    "delivery_address": dup["delivery_address"],
                                },
                            }
                        ),
                        200,
                    )

            verified_items = []
            computed_total = 0.0
            total_qty = 0.0
            farmer_fk = None
            primary_unit = None

            for raw in raw_items:
                if not isinstance(raw, dict):
                    conn.rollback()
                    return jsonify({"success": False, "message": "Each order item must be an object."}), 400

                catalog_row = _lookup_trusted_item(cursor, raw)
                if not catalog_row:
                    conn.rollback()
                    return jsonify({"success": False, "message": f"Unknown or unavailable produce item: {raw.get('name') or raw.get('sku') or raw.get('produce_id') or 'item'}."}), 400

                try:
                    qty_val = float(raw.get("qty") if raw.get("qty") is not None else raw.get("quantity"))
                except (ValueError, TypeError):
                    conn.rollback()
                    return jsonify({"success": False, "message": "Item quantity must be a positive number."}), 400

                if not math.isfinite(qty_val) or qty_val <= 0 or qty_val > 100000:
                    conn.rollback()
                    return jsonify({"success": False, "message": "Item quantity must be between 0 and 100,000."}), 400

                stock_qty = float(catalog_row.get("stock_qty") or 0.0)
                if qty_val > stock_qty:
                    conn.rollback()
                    return jsonify({"success": False, "message": f"Requested quantity for {catalog_row['product_name']} exceeds available stock ({stock_qty})."}), 400

                trusted_price = round(float(catalog_row["price_per_unit"]), 2)
                client_price = raw.get("price")
                if client_price is None:
                    client_price = raw.get("price_per_unit")
                if client_price is None:
                    client_price = raw.get("unit_price")
                if client_price is not None:
                    try:
                        c_price_val = float(client_price)
                    except (ValueError, TypeError):
                        conn.rollback()
                        return jsonify({"success": False, "message": "Invalid item price format."}), 400
                    if abs(c_price_val - trusted_price) > 0.01:
                        conn.rollback()
                        return jsonify({"success": False, "message": f"Price mismatch for {catalog_row['product_name']}. Server verified rate is ₹{trusted_price:.2f}."}), 400

                line_total = round(qty_val * trusted_price, 2)
                computed_total = round(computed_total + line_total, 2)
                total_qty = round(total_qty + qty_val, 3)
                if not primary_unit:
                    primary_unit = catalog_row.get("unit") or "kg"
                if not farmer_fk and catalog_row.get("farmer_id"):
                    farmer_fk = catalog_row["farmer_id"]

                verified_items.append(
                    {
                        "name": catalog_row["product_name"],
                        "sku": catalog_row.get("sku"),
                        "produce_id": catalog_row.get("produce_id"),
                        "qty": qty_val,
                        "unit": catalog_row.get("unit") or "kg",
                        "price": trusted_price,
                        "line_total": line_total,
                    }
                )

            if computed_total <= 0 or total_qty <= 0:
                conn.rollback()
                return jsonify({"success": False, "message": "Computed order total must be positive."}), 400

            client_total = data.get("total_amount")
            if client_total is not None:
                try:
                    c_total_val = float(client_total)
                except (ValueError, TypeError):
                    conn.rollback()
                    return jsonify({"success": False, "message": "Invalid total_amount format."}), 400
                if abs(c_total_val - computed_total) > 0.05:
                    conn.rollback()
                    return jsonify({"success": False, "message": f"Order total mismatch. Verified server total is ₹{computed_total:.2f}."}), 400

            product_name = ", ".join(it["name"] for it in verified_items[:2])
            if len(verified_items) > 2:
                product_name += f" +{len(verified_items) - 2} more"

            items_serialized = json.dumps(verified_items)

            # Prevent rapid duplicate submissions (same user, same items & total within 30s)
            cursor.execute(
                """
                SELECT id, order_code FROM orders
                WHERE user_id = %s
                  AND product_name = %s
                  AND ABS(total_amount - %s) < 0.01
                  AND status = 'pending_payment'
                  AND created_at >= datetime('now', '-30 seconds')
                LIMIT 1
                """
                if getattr(conn, "backend", None) == "sqlite"
                else """
                SELECT id, order_code FROM orders
                WHERE user_id = %s
                  AND product_name = %s
                  AND ABS(total_amount - %s) < 0.01
                  AND status = 'pending_payment'
                  AND created_at >= DATE_SUB(NOW(), INTERVAL 30 SECOND)
                LIMIT 1
                """,
                (user["id"], product_name, computed_total),
            )
            recent_dup = cursor.fetchone()
            if recent_dup:
                conn.rollback()
                return (
                    jsonify(
                        {
                            "success": False,
                            "message": f"Duplicate order prevented. Existing pending order #{recent_dup['order_code']} was just created.",
                            "existing_order_code": recent_dup["order_code"],
                        }
                    ),
                    409,
                )

            avg_unit_price = round(computed_total / total_qty, 2)
            order_code = f"ORD-{int(time.time()) % 1000000:06d}-{random.randint(10, 99)}"

            cursor.execute(
                """
                INSERT INTO orders
                (order_code, user_id, buyer_id, distributor_id, farmer_id, product_name, quantity, unit, price_per_unit, total_amount, status, payment_status, delivery_address, items_json, idempotency_key)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'pending_payment', 'awaiting_payment', %s, %s, %s)
                """,
                (
                    order_code,
                    user["id"],
                    ids.get("buyer_id"),
                    ids.get("distributor_id"),
                    farmer_fk,
                    product_name,
                    total_qty,
                    primary_unit or "kg",
                    avg_unit_price,
                    computed_total,
                    delivery_address,
                    items_serialized,
                    idempotency_key,
                ),
            )
            order_id = cursor.lastrowid

            cursor.execute(
                """
                INSERT INTO notifications (user_id, title, message, type)
                VALUES (%s, 'Order Created - Awaiting Payment', %s, 'info')
                """,
                (
                    user["id"],
                    f"Order #{order_code} for {product_name} (₹{computed_total:.2f}) created and awaiting payment verification.",
                ),
            )
            conn.commit()

        return (
            jsonify(
                {
                    "success": True,
                    "message": f"Order #{order_code} created and awaiting payment verification.",
                    "order": {
                        "id": order_id,
                        "order_code": order_code,
                        "product_name": product_name,
                        "quantity": total_qty,
                        "unit": primary_unit or "kg",
                        "price_per_unit": avg_unit_price,
                        "total_amount": computed_total,
                        "status": "pending_payment",
                        "payment_status": "awaiting_payment",
                        "delivery_address": delivery_address,
                        "items": verified_items,
                    },
                }
            ),
            201,
        )
    except Exception:
        conn.rollback()
        logger.exception("Order creation error")
        return jsonify({"success": False, "message": "Failed to create order."}), 500
    finally:
        conn.close()


@orders_bp.route("/<int:order_id>/payment-confirm", methods=["POST"])
@role_required(["buyer", "wholesaler", "distributor"])
def confirm_order_payment(order_id):
    """
    Requires cryptographically signed gateway webhook verification (`PAYMENT_WEBHOOK_SECRET`).
    Never trusts client/frontend parameters such as `gateway_verified=true`; when no real
    payment gateway secret is configured, returns HTTP 501 so orders honestly remain
    `pending_payment` / `awaiting_payment`.
    """
    user = get_current_user()
    ids = _get_role_profile_ids(user)
    data = request.get_json(silent=True) or request.form

    payment_reference = (data.get("payment_reference") or "").strip()
    webhook_secret = (
        current_app.config.get("PAYMENT_WEBHOOK_SECRET")
        or os.environ.get("PAYMENT_WEBHOOK_SECRET")
        or ""
    ).strip()

    if not webhook_secret:
        return (
            jsonify(
                {
                    "success": False,
                    "payment_gateway_integrated": False,
                    "message": "Real payment gateway integration is not configured yet. Order remains pending_payment / awaiting_payment.",
                }
            ),
            501,
        )

    if not payment_reference or len(payment_reference) < 6:
        return (
            jsonify(
                {
                    "success": False,
                    "message": "A valid payment_reference (>=6 chars) is required.",
                }
            ),
            400,
        )

    provided_sig = (request.headers.get("X-AgriMitra-Gateway-Signature") or "").strip().lower()
    expected_sig = hmac.new(
        webhook_secret.encode("utf-8"),
        f"{order_id}:{payment_reference}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest().lower()
    if not provided_sig or not hmac.compare_digest(provided_sig, expected_sig):
        return (
            jsonify(
                {
                    "success": False,
                    "message": "Invalid or missing payment gateway cryptographic signature.",
                }
            ),
            403,
        )

    conn = get_db_connection()
    try:
        conn.begin_write()
        with conn.cursor() as cursor:
            cursor.execute("SELECT * FROM orders WHERE id = %s FOR UPDATE", (order_id,))
            order = cursor.fetchone()
            if not order:
                conn.rollback()
                return jsonify({"success": False, "message": "Order not found."}), 404

            owns = (
                order.get("user_id") == user["id"]
                or (ids.get("buyer_id") and order.get("buyer_id") == ids["buyer_id"])
                or (ids.get("distributor_id") and order.get("distributor_id") == ids["distributor_id"])
            )
            if not owns:
                conn.rollback()
                return jsonify({"success": False, "message": "Access denied."}), 403

            if order["payment_status"] in ("payment_confirmed", "settled"):
                conn.rollback()
                return jsonify({"success": False, "message": "Payment is already confirmed for this order."}), 409

            cursor.execute(
                """
                UPDATE orders
                SET payment_status = 'payment_confirmed',
                    status = 'confirmed',
                    payment_reference = %s
                WHERE id = %s
                """,
                (payment_reference[:100], order_id),
            )
            cursor.execute(
                """
                INSERT INTO notifications (user_id, title, message, type)
                VALUES (%s, 'Payment Confirmed', %s, 'success')
                """,
                (user["id"], f"Payment verified (Ref: {payment_reference[:32]}) for Order #{order['order_code']}."),
            )
            conn.commit()

        return jsonify(
            {
                "success": True,
                "message": f"Payment confirmed for Order #{order['order_code']}.",
                "order": {
                    "id": order_id,
                    "order_code": order["order_code"],
                    "status": "confirmed",
                    "payment_status": "payment_confirmed",
                    "payment_reference": payment_reference[:100],
                },
            }
        )
    except Exception:
        conn.rollback()
        logger.exception("Payment confirmation failed for order %s", order_id)
        return jsonify({"success": False, "message": "Failed to confirm payment."}), 500
    finally:
        conn.close()
