import json
import time
from datetime import datetime
from flask import Blueprint, Response, jsonify, request
from database.db import query_db
from services.auction_service import place_bid
from services.broadcaster import broadcaster
from utils.auth import get_current_user, role_required

auction_bp = Blueprint("auction", __name__, url_prefix="/api/auctions")


def _get_authenticated_bidder():
    user = get_current_user()
    if not user:
        return None
    role = user.get("role")
    if role == "distributor":
        prof = query_db("SELECT id, distributor_code AS code, business_name FROM distributors WHERE user_id = %s", (user["id"],), one=True)
        if prof:
            return {"user_id": user["id"], "role": role, "profile_id": prof["id"], "code": prof["code"], "business_name": prof["business_name"]}
    if role == "wholesaler":
        prof = query_db("SELECT id, wholesaler_code AS code, business_name FROM wholesalers WHERE user_id = %s", (user["id"],), one=True)
        if prof:
            return {"user_id": user["id"], "role": role, "profile_id": prof["id"], "code": prof["code"], "business_name": prof["business_name"]}
    return None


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


@auction_bp.route("", methods=["GET"])
def list_auctions():
    status_filter = request.args.get("status")

    query = """
        SELECT a.id, a.lot_code, a.product_name, a.category, a.description,
               a.quality_grade, a.quality_specs, a.quantity, a.unit, a.starting_price,
               a.min_increment, a.current_highest_bid, a.current_highest_bidder_id,
               a.highest_bidder_user_id,
               a.start_time, a.end_time, a.status, a.image_url, a.hub_location,
               f.fpo_name, f.fpo_code,
               (SELECT COUNT(*) FROM bids WHERE auction_id = a.id) AS total_bids,
               (SELECT COUNT(DISTINCT COALESCE(bidder_user_id, distributor_id)) FROM bids WHERE auction_id = a.id) AS total_bidders
        FROM auctions a
        JOIN fpos f ON a.fpo_id = f.id
    """
    params = []
    if status_filter:
        query += " WHERE a.status = %s"
        params.append(status_filter)
    query += " ORDER BY (CASE WHEN a.status = 'active' THEN 1 ELSE 0 END) DESC, a.id ASC"

    auctions = query_db(query, tuple(params))
    now = datetime.now()

    for a in auctions:
        a["quantity"] = float(a["quantity"])
        a["starting_price"] = float(a["starting_price"])
        a["min_increment"] = float(a["min_increment"])
        a["current_highest_bid"] = float(a["current_highest_bid"])

        end_dt = to_datetime(a["end_time"])
        if a["status"] == "active":
            diff = int((end_dt - now).total_seconds())
            a["seconds_remaining"] = max(0, diff)
            hours = max(0, diff) // 3600
            minutes = (max(0, diff) % 3600) // 60
            seconds = max(0, diff) % 60
            a["time_remaining_formatted"] = f"{hours:02d}:{minutes:02d}:{seconds:02d}"
        else:
            a["seconds_remaining"] = 0
            a["time_remaining_formatted"] = "00:00:00"

    return jsonify({"success": True, "auctions": auctions})


@auction_bp.route("/<int:auction_id>", methods=["GET"])
def get_auction(auction_id):
    auction = query_db(
        """
        SELECT a.id, a.lot_code, a.product_name, a.category, a.description,
               a.quality_grade, a.quality_specs, a.quantity, a.unit, a.starting_price,
               a.min_increment, a.current_highest_bid, a.current_highest_bidder_id,
               a.highest_bidder_user_id,
               a.start_time, a.end_time, a.status, a.image_url, a.hub_location,
               f.fpo_name, f.fpo_code, f.warehouse_location,
               f.user_id AS fpo_user_id,
               d.distributor_code,
               w.wholesaler_code,
               u.full_name AS leading_user_name
        FROM auctions a
        JOIN fpos f ON a.fpo_id = f.id
        LEFT JOIN users u ON a.highest_bidder_user_id = u.id
        LEFT JOIN distributors d ON u.id = d.user_id
        LEFT JOIN wholesalers w ON u.id = w.user_id
        WHERE a.id = %s
        """,
        (auction_id,),
        one=True,
    )

    if not auction:
        return jsonify({"success": False, "message": "Auction not found."}), 404

    now = datetime.now()
    end_dt = to_datetime(auction["end_time"])
    diff = int((end_dt - now).total_seconds())
    auction["seconds_remaining"] = max(0, diff) if auction["status"] == "active" else 0
    hours = max(0, diff) // 3600
    minutes = (max(0, diff) % 3600) // 60
    seconds = max(0, diff) % 60
    auction["time_remaining_formatted"] = f"{hours:02d}:{minutes:02d}:{seconds:02d}"

    auction["quantity"] = float(auction["quantity"])
    auction["starting_price"] = float(auction["starting_price"])
    auction["min_increment"] = float(auction["min_increment"])
    auction["current_highest_bid"] = float(auction["current_highest_bid"])
    auction["minimum_next_bid"] = round(auction["current_highest_bid"] + auction["min_increment"], 2)

    code = auction.get("distributor_code") or auction.get("wholesaler_code")
    if code:
        code_suffix = code.split("-")[-1]
        auction["leading_bidder_tag"] = f"Bidder #{code_suffix}"
    elif auction.get("highest_bidder_user_id"):
        auction["leading_bidder_tag"] = f"Bidder #{auction['highest_bidder_user_id']}"
    else:
        auction["leading_bidder_tag"] = "None"

    viewer = get_current_user()
    if viewer and (
        viewer["id"] == auction.get("fpo_user_id")
        or viewer["id"] == auction.get("highest_bidder_user_id")
    ):
        auction["leading_bidder_name"] = auction.get("leading_user_name") or auction["leading_bidder_tag"]
    else:
        auction["leading_bidder_name"] = auction["leading_bidder_tag"]
    auction.pop("leading_user_name", None)
    auction.pop("fpo_user_id", None)

    bids = query_db(
        """
        SELECT id, bidder_tag, bid_amount, DATE_FORMAT(bid_time, '%%h:%%i %%p') AS formatted_time
        FROM bids
        WHERE auction_id = %s
        ORDER BY bid_amount DESC, id DESC
        LIMIT 10
        """,
        (auction_id,),
    )
    for b in bids:
        b["bid_amount"] = float(b["bid_amount"])
    auction["recent_bids"] = bids

    return jsonify({"success": True, "auction": auction})


@auction_bp.route("/<int:auction_id>/bids", methods=["GET"])
def get_bids(auction_id):
    auction = query_db("SELECT id FROM auctions WHERE id = %s", (auction_id,), one=True)
    if not auction:
        return jsonify({"success": False, "message": "Auction not found."}), 404

    bids = query_db(
        """
        SELECT id, bidder_tag, bid_amount, DATE_FORMAT(bid_time, '%%h:%%i %%p') AS formatted_time, bid_time
        FROM bids
        WHERE auction_id = %s
        ORDER BY bid_amount DESC, id DESC
        """,
        (auction_id,),
    )
    for b in bids:
        b["bid_amount"] = float(b["bid_amount"])
    return jsonify({"success": True, "bids": bids})


@auction_bp.route("/<int:auction_id>/bids", methods=["POST"])
@role_required(["distributor", "wholesaler"])
def place_new_bid(auction_id):
    data = request.get_json(silent=True) or request.form
    bid_amount = data.get("bid_amount") or data.get("bid")

    if bid_amount is None or str(bid_amount).strip() == "":
        return jsonify({"success": False, "message": "Bid amount is required."}), 400

    bidder = _get_authenticated_bidder()
    if not bidder:
        return jsonify({"success": False, "message": "Distributor or wholesaler profile not found."}), 403

    success, result = place_bid(auction_id, bidder["user_id"], bid_amount)
    if success:
        return jsonify({"success": True, "data": result}), 200
    return jsonify({"success": False, "message": result}), 400


@auction_bp.route("/<int:auction_id>/stream", methods=["GET"])
def stream_auction(auction_id):
    """
    Server-Sent Events (SSE) endpoint.
    Emits both named `bid` events and `status` events while remaining compatible with generic `onmessage`.
    """

    def event_stream():
        q = broadcaster.subscribe(auction_id)
        try:
            initial_auction = query_db(
                """
                SELECT current_highest_bid, current_highest_bidder_id, highest_bidder_user_id, end_time, status
                FROM auctions WHERE id = %s
                """,
                (auction_id,),
                one=True,
            )

            if initial_auction:
                now = datetime.now()
                end_dt = to_datetime(initial_auction["end_time"])
                time_left = max(0, int((end_dt - now).total_seconds()))
                init_payload = {
                    "type": "init",
                    "auction_id": auction_id,
                    "highest_bid": float(initial_auction["current_highest_bid"]),
                    "time_remaining_seconds": time_left,
                    "status": initial_auction["status"],
                }
                yield f"event: status\ndata: {json.dumps(init_payload)}\n\n"

            while True:
                try:
                    raw_msg = q.get(timeout=15.0)
                    parsed = json.loads(raw_msg)
                    evt_type = parsed.get("type")
                    if evt_type == "new_bid":
                        yield f"event: bid\ndata: {raw_msg}\n\n"
                    elif evt_type == "auction_ended":
                        status_payload = dict(parsed)
                        status_payload.setdefault("status", "closed")
                        status_payload.setdefault("final_price", parsed.get("winning_rate"))
                        yield f"event: status\ndata: {json.dumps(status_payload)}\n\n"
                    else:
                        yield f"data: {raw_msg}\n\n"
                except Exception:
                    yield ": ping\n\n"
        finally:
            broadcaster.unsubscribe(auction_id, q)

    return Response(
        event_stream(),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
