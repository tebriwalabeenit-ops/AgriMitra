import random
import time
from flask import Blueprint, jsonify, request
from database.db import execute_db, query_db
from utils.auth import get_current_user, role_required

farmer_bp = Blueprint("farmer", __name__, url_prefix="/api/farmer")


def _get_authenticated_farmer_id():
    user = get_current_user()
    if not user or user.get("role") != "farmer":
        return None
    f = query_db("SELECT id FROM farmers WHERE user_id = %s", (user["id"],), one=True)
    return f["id"] if f else None


@farmer_bp.route("/dashboard", methods=["GET"])
@role_required(["farmer"])
def dashboard():
    farmer_id = _get_authenticated_farmer_id()
    if not farmer_id:
        return jsonify({"success": False, "message": "Farmer profile not found."}), 404

    crops = query_db(
        """
        SELECT id, crop_name, variety, quantity, unit, expected_price, location, status, created_at
        FROM produce
        WHERE farmer_id = %s
        ORDER BY id DESC
        """,
        (farmer_id,),
    )

    active_crops = [c for c in crops if c["status"] == "active"]
    sold_crops = [c for c in crops if c["status"] == "sold"]

    reqs = query_db(
        """
        SELECT fr.id, fr.req_code, fr.crop_name, fr.quantity, fr.unit,
               fr.pickup_location, fr.destination_location, fr.pickup_window,
               fr.status, fr.compensation, fr.trip_distance_km, fr.created_at,
               u.full_name AS delivery_agent_name, da.vehicle_type
        FROM farmer_requirements fr
        LEFT JOIN delivery_agents da ON fr.delivery_agent_id = da.id
        LEFT JOIN users u ON da.user_id = u.id
        WHERE fr.farmer_id = %s
        ORDER BY fr.id DESC
        """,
        (farmer_id,),
    )

    payout_row = query_db(
        """
        SELECT COALESCE(SUM(total_amount), 0) AS total
        FROM orders
        WHERE farmer_id = %s AND payment_status = 'settled'
        """,
        (farmer_id,),
        one=True,
    )
    settled_total = float(payout_row["total"]) if payout_row else 0.0

    # Reference mandi price board clearly marked as static reference data (not live exchange feed)
    reference_mandi_rates = [
        {"crop": "Paddy (Common)", "mandi": "Krishnagiri APMC (Reference)", "rate": 2350, "unit": "Qtl", "is_reference": True},
        {"crop": "Tomato (Hybrid)", "mandi": "Rayakottai Mandi (Reference)", "rate": 26, "unit": "kg", "is_reference": True},
        {"crop": "Onion (Nashik Red)", "mandi": "Dharmapuri APMC (Reference)", "rate": 34, "unit": "kg", "is_reference": True},
        {"crop": "Wheat (Sharbati)", "mandi": "Regional Mandi (Reference)", "rate": 2980, "unit": "Qtl", "is_reference": True},
        {"crop": "Cotton (Medium Staple)", "mandi": "Salem Cotton Market (Reference)", "rate": 7200, "unit": "Qtl", "is_reference": True},
    ]

    return jsonify(
        {
            "success": True,
            "metrics": {
                "active_listings_count": len(active_crops),
                "sold_listings_count": len(sold_crops),
                "pending_requirements_count": sum(1 for r in reqs if r["status"] == "pending"),
                "in_transit_requirements_count": sum(1 for r in reqs if r["status"] in ("accepted", "in_transit")),
                "delivered_requirements_count": sum(1 for r in reqs if r["status"] == "delivered"),
                "settled_payouts_total": settled_total,
            },
            "produce": crops,
            "requirements": reqs,
            "mandi_rates": reference_mandi_rates,
        }
    )


@farmer_bp.route("/produce", methods=["GET"])
@role_required(["farmer"])
def get_produce():
    farmer_id = _get_authenticated_farmer_id()
    if not farmer_id:
        return jsonify({"success": False, "message": "Farmer profile not found."}), 404

    crops = query_db(
        """
        SELECT id, crop_name, variety, quantity, unit, expected_price, location, status, created_at
        FROM produce
        WHERE farmer_id = %s
        ORDER BY id DESC
        """,
        (farmer_id,),
    )
    for c in crops:
        c["quantity"] = float(c["quantity"])
        c["expected_price"] = float(c["expected_price"])
    return jsonify({"success": True, "produce": crops})


@farmer_bp.route("/produce", methods=["POST"])
@role_required(["farmer"])
def add_produce():
    farmer_id = _get_authenticated_farmer_id()
    if not farmer_id:
        return jsonify({"success": False, "message": "Farmer profile not found."}), 404

    data = request.get_json(silent=True) or request.form

    crop_name = (data.get("crop_name") or data.get("crop-select") or "").strip()
    variety = (data.get("variety") or data.get("crop-variety") or "Standard").strip()
    quantity = data.get("quantity") or data.get("crop-qty")
    unit = (data.get("unit") or data.get("crop-unit") or "kg").strip()
    expected_price = data.get("expected_price") or data.get("crop-price")
    location = (data.get("location") or data.get("crop-location") or "Local APMC Warehouse").strip()

    if not crop_name:
        return jsonify({"success": False, "message": "Crop name is required."}), 400

    try:
        qty_val = float(quantity)
        price_val = float(expected_price)
        if qty_val <= 0 or price_val <= 0:
            return jsonify({"success": False, "message": "Quantity and price must be greater than zero."}), 400
    except (ValueError, TypeError):
        return jsonify({"success": False, "message": "Quantity and price must be valid positive numbers."}), 400

    produce_id = execute_db(
        """
        INSERT INTO produce (farmer_id, crop_name, variety, quantity, unit, expected_price, location, status)
        VALUES (%s, %s, %s, %s, %s, %s, %s, 'active')
        """,
        (farmer_id, crop_name, variety, qty_val, unit, price_val, location),
    )

    return (
        jsonify(
            {
                "success": True,
                "message": f"{crop_name} listed successfully!",
                "produce": {
                    "id": produce_id,
                    "crop_name": crop_name,
                    "variety": variety,
                    "quantity": qty_val,
                    "unit": unit,
                    "expected_price": price_val,
                    "location": location,
                    "status": "active",
                },
            }
        ),
        201,
    )


@farmer_bp.route("/produce/<int:produce_id>/sold", methods=["POST"])
@role_required(["farmer"])
def mark_sold(produce_id):
    farmer_id = _get_authenticated_farmer_id()
    if not farmer_id:
        return jsonify({"success": False, "message": "Farmer profile not found."}), 404

    produce = query_db("SELECT id, farmer_id, crop_name FROM produce WHERE id = %s", (produce_id,), one=True)
    if not produce:
        return jsonify({"success": False, "message": "Produce listing not found."}), 404

    if produce["farmer_id"] != farmer_id:
        return jsonify({"success": False, "message": "Access denied. You do not own this produce listing."}), 403

    execute_db("UPDATE produce SET status = 'sold' WHERE id = %s AND farmer_id = %s", (produce_id, farmer_id))
    return jsonify({"success": True, "message": f"{produce['crop_name']} marked as sold!"})


@farmer_bp.route("/requirements", methods=["GET"])
@role_required(["farmer"])
def get_requirements():
    farmer_id = _get_authenticated_farmer_id()
    if not farmer_id:
        return jsonify({"success": False, "message": "Farmer profile not found."}), 404

    reqs = query_db(
        """
        SELECT fr.id, fr.req_code, fr.crop_name, fr.quantity, fr.unit,
               fr.pickup_location, fr.destination_location, fr.pickup_window,
               fr.notes, fr.status, fr.compensation, fr.trip_distance_km, fr.created_at,
               fr.accepted_at, fr.delivered_at,
               u.full_name AS delivery_agent_name, da.vehicle_type
        FROM farmer_requirements fr
        LEFT JOIN delivery_agents da ON fr.delivery_agent_id = da.id
        LEFT JOIN users u ON da.user_id = u.id
        WHERE fr.farmer_id = %s
        ORDER BY fr.id DESC
        """,
        (farmer_id,),
    )

    for r in reqs:
        r["quantity"] = float(r["quantity"])
        r["compensation"] = float(r["compensation"])
        r["trip_distance_km"] = float(r["trip_distance_km"])

    return jsonify({"success": True, "requirements": reqs})


@farmer_bp.route("/requirements", methods=["POST"])
@role_required(["farmer"])
def create_requirement():
    farmer_id = _get_authenticated_farmer_id()
    if not farmer_id:
        return jsonify({"success": False, "message": "Farmer profile not found."}), 404

    data = request.get_json(silent=True) or request.form

    crop_name = (data.get("crop_name") or "").strip()
    quantity = data.get("quantity")
    unit = (data.get("unit") or "kg").strip()
    pickup_location = (data.get("pickup_location") or "").strip()
    destination_location = (data.get("destination_location") or "").strip()
    pickup_window = (data.get("pickup_window") or "Morning Slot (09:00 - 12:00)").strip()
    notes = (data.get("notes") or "").strip()

    if not crop_name or not pickup_location or not destination_location:
        return jsonify({"success": False, "message": "Crop, pickup location, and destination are required."}), 400

    try:
        qty_val = float(quantity)
        if qty_val <= 0:
            return jsonify({"success": False, "message": "Quantity must be greater than zero."}), 400
    except (ValueError, TypeError):
        return jsonify({"success": False, "message": "Invalid quantity."}), 400

    distance_km = round(15.0 + (qty_val % 20), 1)
    compensation = round(300.0 + (distance_km * 12.5) + (qty_val * 0.25), 2)

    req_code = None
    for _ in range(20):
        candidate = f"FM-{int(time.time()) % 100000:05d}{random.randint(10, 99)}"
        if not query_db("SELECT id FROM farmer_requirements WHERE req_code = %s", (candidate,), one=True):
            req_code = candidate
            break
    if not req_code:
        req_code = f"FM-{int(time.time() * 1000) % 10000000}"

    req_id = execute_db(
        """
        INSERT INTO farmer_requirements
        (req_code, farmer_id, crop_name, quantity, unit, pickup_location, destination_location, pickup_window, notes, compensation, trip_distance_km, status)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'pending')
        """,
        (req_code, farmer_id, crop_name, qty_val, unit, pickup_location, destination_location, pickup_window, notes, compensation, distance_km),
    )

    return (
        jsonify(
            {
                "success": True,
                "message": f"Delivery requirement #{req_code} posted successfully!",
                "requirement": {
                    "id": req_id,
                    "req_code": req_code,
                    "crop_name": crop_name,
                    "quantity": qty_val,
                    "unit": unit,
                    "pickup_location": pickup_location,
                    "destination_location": destination_location,
                    "compensation": compensation,
                    "trip_distance_km": distance_km,
                    "status": "pending",
                },
            }
        ),
        201,
    )
