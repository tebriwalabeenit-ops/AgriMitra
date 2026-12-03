import base64
import logging
import os
import random
import time
from datetime import datetime, timedelta
from flask import Blueprint, current_app, jsonify, request
from database.db import execute_db, query_db
from services.auction_service import finalize_auction
from utils.auth import get_current_user, role_required

logger = logging.getLogger("agrimitra.fpo")

fpo_bp = Blueprint("fpo", __name__, url_prefix="/api/fpo")

MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB per uploaded produce photo
ALLOWED_IMAGE_EXTS = {"jpg", "jpeg", "png", "webp", "gif"}


def to_datetime(val):
    if isinstance(val, datetime):
        return val
    if isinstance(val, str):
        val_clean = val.split(".")[0]
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
            try:
                return datetime.strptime(val_clean, fmt)
            except ValueError:
                pass
    return datetime.now()


def _get_authenticated_fpo_id():
    user = get_current_user()
    if not user or user.get("role") != "fpo":
        return None
    f = query_db("SELECT id FROM fpos WHERE user_id = %s", (user["id"],), one=True)
    return f["id"] if f else None


def _is_valid_image_bytes(raw_bytes):
    if not raw_bytes or len(raw_bytes) > MAX_IMAGE_BYTES:
        return False
    if raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return True
    if raw_bytes.startswith(b"\xff\xd8\xff"):
        return True
    if raw_bytes.startswith((b"GIF87a", b"GIF89a")):
        return True
    if raw_bytes.startswith(b"RIFF") and len(raw_bytes) >= 12 and raw_bytes[8:12] == b"WEBP":
        return True
    return False


def _save_base64_image(image_data, prefix):
    if not isinstance(image_data, str) or not image_data.startswith("data:image/") or ";base64," not in image_data:
        return None
    header, encoded = image_data.split(";base64,", 1)
    ext = header.split("/")[-1].split("+")[0].lower()
    if ext not in ALLOWED_IMAGE_EXTS:
        ext = "jpg"
    raw_bytes = base64.b64decode(encoded, validate=True)
    if not _is_valid_image_bytes(raw_bytes):
        raise ValueError("Unsupported or oversized image payload (max 5 MB PNG/JPG/WEBP/GIF).")
    uploads_dir = os.path.join(current_app.root_path, "assets", "uploads")
    os.makedirs(uploads_dir, exist_ok=True)
    filename = f"{prefix}_{int(time.time())}_{random.randint(1000, 9999)}.{ext}"
    file_path = os.path.join(uploads_dir, filename)
    with open(file_path, "wb") as fh:
        fh.write(raw_bytes)
    return f"assets/uploads/{filename}", filename


@fpo_bp.route("/dashboard", methods=["GET"])
@role_required(["fpo"])
def dashboard():
    fpo_id = _get_authenticated_fpo_id()
    if not fpo_id:
        return jsonify({"success": False, "message": "FPO profile not found."}), 404

    fpo = query_db("SELECT * FROM fpos WHERE id = %s", (fpo_id,), one=True)
    if not fpo:
        return jsonify({"success": False, "message": "FPO profile not found."}), 404

    auctions = query_db(
        """
        SELECT id, lot_code, product_name, category, quantity, unit, starting_price,
               current_highest_bid, status, start_time, end_time, image_url
        FROM auctions
        WHERE fpo_id = %s
        ORDER BY id DESC
        """,
        (fpo_id,),
    )

    active_auctions = [a for a in auctions if a["status"] == "active"]
    upcoming_auctions = [a for a in auctions if a["status"] == "upcoming"]
    completed_auctions = [a for a in auctions if a["status"] == "ended"]

    return jsonify(
        {
            "success": True,
            "organization": {
                "name": fpo["fpo_name"],
                "fpo_code": fpo["fpo_code"],
                "reg_number": fpo.get("reg_number") or fpo["fpo_code"],
                "active_auctions": len(active_auctions),
                "upcoming_auctions": len(upcoming_auctions),
                "completed_auctions": len(completed_auctions),
            },
            "auctions": {
                "active": active_auctions,
                "upcoming": upcoming_auctions,
                "completed": completed_auctions,
            },
        }
    )


@fpo_bp.route("/auctions", methods=["GET"])
@role_required(["fpo"])
def get_auctions():
    fpo_id = _get_authenticated_fpo_id()
    if not fpo_id:
        return jsonify({"success": False, "message": "FPO profile not found."}), 404

    auctions = query_db(
        """
        SELECT a.id, a.lot_code, a.product_name, a.category, a.description,
               a.quality_grade, a.quality_specs, a.quantity, a.unit, a.starting_price,
               a.min_increment, a.current_highest_bid, a.current_highest_bidder_id,
               a.start_time, a.end_time, a.status, a.image_url, a.hub_location,
               COALESCE(du.full_name, d.business_name) AS highest_bidder_business,
               (SELECT COUNT(*) FROM bids WHERE auction_id = a.id) AS total_bids,
               (SELECT COUNT(DISTINCT COALESCE(bidder_user_id, distributor_id)) FROM bids WHERE auction_id = a.id) AS total_bidders
        FROM auctions a
        LEFT JOIN distributors d ON a.current_highest_bidder_id = d.id
        LEFT JOIN users du ON a.highest_bidder_user_id = du.id
        WHERE a.fpo_id = %s
        ORDER BY a.id DESC
        """,
        (fpo_id,),
    )

    now = datetime.now()
    for a in auctions:
        a["quantity"] = float(a["quantity"])
        a["starting_price"] = float(a["starting_price"])
        a["min_increment"] = float(a["min_increment"])
        a["current_highest_bid"] = float(a["current_highest_bid"])
        start_dt = to_datetime(a["start_time"])
        end_dt = to_datetime(a["end_time"])

        if a["status"] != "ended":
            if start_dt <= now < end_dt:
                a["status"] = "active"
            elif now < start_dt:
                a["status"] = "upcoming"
            else:
                a["status"] = "ended"

        a["seconds_remaining"] = max(0, int((end_dt - now).total_seconds())) if a["status"] == "active" else 0
        a["start_date_formatted"] = start_dt.strftime("%d %B")
        a["start_time_formatted"] = start_dt.strftime("%I:%M %p")
        diff_hours = max(1, round((end_dt - start_dt).total_seconds() / 3600))
        a["duration_formatted"] = f"{diff_hours} Hour" if diff_hours == 1 else f"{diff_hours} Hours"

    return jsonify({"success": True, "auctions": auctions})


@fpo_bp.route("/auctions", methods=["POST"])
@role_required(["fpo"])
def create_auction():
    fpo_id = _get_authenticated_fpo_id()
    if not fpo_id:
        return jsonify({"success": False, "message": "FPO profile not found."}), 404

    data = request.get_json(silent=True) or request.form

    product_name = (
        data.get("product_name")
        or data.get("title")
        or data.get("name")
        or data.get("bidding-product-name")
        or data.get("product-name")
        or ""
    ).strip()

    category = (
        data.get("category")
        or data.get("crop_category")
        or data.get("bidding-category")
        or data.get("product-category")
        or "grains"
    ).strip()

    description = (
        data.get("description")
        or data.get("bidding-description")
        or data.get("product-description")
        or ""
    ).strip()

    quality_grade = (data.get("quality_grade") or data.get("quality-grade") or "A").strip()
    quality_specs = (data.get("quality_specs") or data.get("quality-specs") or "Mandi Verified QC").strip()
    quantity = data.get("quantity") or data.get("quantity-input")
    unit = (data.get("unit") or data.get("quantity-unit-select") or "kg").strip()
    starting_price = data.get("starting_price") or data.get("start-price-input") or data.get("price")
    min_increment = data.get("min_increment") or data.get("bid-increment-input") or 0.50

    bidding_date = data.get("schedule_date") or data.get("schedule-date")
    start_time_str = data.get("schedule_start") or data.get("schedule-start") or "10:00"
    end_time_str = data.get("schedule_end") or data.get("schedule-end") or "11:00"

    if not product_name:
        return jsonify({"success": False, "message": "Product name is required."}), 400

    try:
        qty_val = float(quantity) if quantity is not None else 5000.0
        start_price_val = float(starting_price) if starting_price is not None else 28.0
        min_inc_val = float(min_increment) if min_increment is not None else 0.50
        if qty_val <= 0 or start_price_val <= 0 or min_inc_val <= 0:
            return jsonify({"success": False, "message": "Quantity, starting price, and increment must be positive."}), 400
    except (ValueError, TypeError):
        return jsonify({"success": False, "message": "Invalid numeric values provided."}), 400

    now = datetime.now()
    if bidding_date:
        try:
            start_dt = datetime.strptime(f"{bidding_date} {start_time_str}", "%Y-%m-%d %H:%M")
            end_dt = datetime.strptime(f"{bidding_date} {end_time_str}", "%Y-%m-%d %H:%M")
        except ValueError:
            return jsonify({"success": False, "message": "Invalid schedule date/time format."}), 400
    else:
        start_dt = now
        end_dt = now + timedelta(hours=1)

    if start_dt > now:
        status = "upcoming"
        if end_dt <= start_dt:
            end_dt = start_dt + timedelta(hours=1)
    else:
        if end_dt <= now:
            start_dt = now
            end_dt = now + timedelta(hours=1)
        status = "active" if start_dt <= now < end_dt else ("upcoming" if now < start_dt else "ended")

    clean_prefix = "".join(c for c in product_name.upper() if c.isalpha())[:3] or "AGR"
    lot_code = None
    for _ in range(30):
        candidate = f"TRD-{clean_prefix}-{random.randint(100, 999)}"
        if not query_db("SELECT id FROM auctions WHERE lot_code = %s", (candidate,), one=True):
            lot_code = candidate
            break
    if not lot_code:
        lot_code = f"TRD-{clean_prefix}-{int(time.time()) % 100000}"

    custom_img = data.get("image_url") or data.get("image") or data.get("produce_image")
    image_data = data.get("image_data")
    img = None

    if image_data:
        try:
            img, _ = _save_base64_image(image_data, f"produce_{lot_code.replace('-', '_')}")
        except Exception as exc:
            return jsonify({"success": False, "message": str(exc) if isinstance(exc, ValueError) else "Invalid image upload."}), 400
    elif custom_img and isinstance(custom_img, str) and custom_img.strip():
        candidate_img = custom_img.strip()
        if candidate_img.startswith("assets/"):
            img = candidate_img

    if not img:
        p_lower = product_name.lower()
        for key, path in (
            ("wheat", "assets/produce/wheat.jpg"),
            ("potato", "assets/produce/potato.jpg"),
            ("onion", "assets/produce/onion.jpg"),
            ("rice", "assets/produce/rice.jpg"),
            ("paddy", "assets/produce/rice.jpg"),
            ("chana", "assets/produce/chana.jpg"),
            ("chickpea", "assets/produce/chana.jpg"),
            ("tomato", "assets/produce/tomato.jpg"),
            ("mustard", "assets/produce/mustard.jpg"),
            ("apple", "assets/produce/apple.jpg"),
            ("cauliflower", "assets/produce/cauliflower.jpg"),
        ):
            if key in p_lower:
                img = path
                break
        if not img:
            img = "assets/produce/wheat.jpg"

    auction_id = execute_db(
        """
        INSERT INTO auctions
        (lot_code, fpo_id, product_name, category, description, quality_grade, quality_specs,
         quantity, unit, starting_price, min_increment, current_highest_bid, start_time, end_time,
         status, image_url, hub_location)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'Central Mandi Hub')
        """,
        (
            lot_code,
            fpo_id,
            product_name,
            category,
            description,
            quality_grade,
            quality_specs,
            qty_val,
            unit,
            start_price_val,
            min_inc_val,
            start_price_val,
            start_dt,
            end_dt,
            status,
            img,
        ),
    )

    diff_hours = max(1, round((end_dt - start_dt).total_seconds() / 3600))
    duration_str = f"{diff_hours} Hour" if diff_hours == 1 else f"{diff_hours} Hours"

    return (
        jsonify(
            {
                "success": True,
                "message": f"Live Bidding session for {product_name} (Lot #{lot_code}) created successfully!",
                "lot_code": lot_code,
                "auction_id": auction_id,
                "status": status,
                "auction": {
                    "id": auction_id,
                    "lot_code": lot_code,
                    "product_name": product_name,
                    "status": status,
                    "starting_price": start_price_val,
                    "quantity": qty_val,
                    "unit": unit,
                    "min_increment": min_inc_val,
                    "start_time": str(start_dt),
                    "end_time": str(end_dt),
                    "start_date_formatted": start_dt.strftime("%d %B"),
                    "start_time_formatted": start_dt.strftime("%I:%M %p"),
                    "duration_formatted": duration_str,
                    "image_url": img,
                    "hub_location": "Central Mandi Hub",
                },
            }
        ),
        201,
    )


@fpo_bp.route("/auctions/<int:auction_id>/close", methods=["POST"])
@role_required(["fpo"])
def close_auction(auction_id):
    fpo_id = _get_authenticated_fpo_id()
    if not fpo_id:
        return jsonify({"success": False, "message": "FPO profile not found."}), 404

    auction = query_db("SELECT id, fpo_id, status FROM auctions WHERE id = %s", (auction_id,), one=True)
    if not auction:
        return jsonify({"success": False, "message": "Auction not found."}), 404

    if auction["fpo_id"] != fpo_id:
        return jsonify({"success": False, "message": "Access denied. You do not own this auction."}), 403

    success, result = finalize_auction(auction_id)
    if success:
        return jsonify({"success": True, "data": result})
    return jsonify({"success": False, "message": result}), 400


@fpo_bp.route("/upload-image", methods=["POST"])
@role_required(["fpo"])
def upload_image():
    """Authenticated produce image upload endpoint with size & content validation."""
    fpo_id = _get_authenticated_fpo_id()
    if not fpo_id:
        return jsonify({"success": False, "message": "FPO profile not found."}), 404

    if "file" in request.files:
        file = request.files["file"]
        if file and file.filename:
            raw_bytes = file.read(MAX_IMAGE_BYTES + 1)
            if not _is_valid_image_bytes(raw_bytes):
                return jsonify({"success": False, "message": "Invalid or oversized image file (max 5 MB PNG/JPG/WEBP/GIF)."}), 400
            ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else "jpg"
            if ext not in ALLOWED_IMAGE_EXTS:
                ext = "jpg"
            uploads_dir = os.path.join(current_app.root_path, "assets", "uploads")
            os.makedirs(uploads_dir, exist_ok=True)
            filename = f"upload_{fpo_id}_{int(time.time())}_{random.randint(1000, 9999)}.{ext}"
            file_path = os.path.join(uploads_dir, filename)
            with open(file_path, "wb") as fh:
                fh.write(raw_bytes)
            return jsonify({"success": True, "image_url": f"assets/uploads/{filename}", "filename": filename})

    data = request.get_json(silent=True) or {}
    image_data = data.get("image_data")
    if image_data:
        try:
            saved = _save_base64_image(image_data, f"upload_{fpo_id}")
            if saved:
                rel_url, filename = saved
                return jsonify({"success": True, "image_url": rel_url, "filename": filename})
        except ValueError as exc:
            return jsonify({"success": False, "message": str(exc)}), 400
        except Exception:
            logger.exception("Image upload decode failed")
            return jsonify({"success": False, "message": "Failed to process image data."}), 400

    return jsonify({"success": False, "message": "No valid image file or image_data provided."}), 400
