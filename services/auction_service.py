import logging
import math
from datetime import datetime
from database.db import get_db_connection
from services.broadcaster import broadcaster

logger = logging.getLogger("agrimitra.auction")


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


def _resolve_bidder_in_tx(cursor, bidder_user_id):
    cursor.execute("SELECT id, role, full_name FROM users WHERE id = %s", (bidder_user_id,))
    user = cursor.fetchone()
    if not user:
        return None
    role = user["role"]
    if role == "distributor":
        cursor.execute("SELECT id, distributor_code AS code, business_name FROM distributors WHERE user_id = %s", (bidder_user_id,))
        prof = cursor.fetchone()
        if prof:
            return {"user_id": bidder_user_id, "role": role, "profile_id": prof["id"], "code": prof["code"], "name": prof["business_name"]}
    elif role == "wholesaler":
        cursor.execute("SELECT id, wholesaler_code AS code, business_name FROM wholesalers WHERE user_id = %s", (bidder_user_id,))
        prof = cursor.fetchone()
        if prof:
            return {"user_id": bidder_user_id, "role": role, "profile_id": prof["id"], "code": prof["code"], "name": prof["business_name"]}
    return None


def place_bid(auction_id, bidder_user_id, bid_amount):
    """
    Executes an atomic bid placement using DB-specific write serialization:
    - MySQL: row lock via `SELECT ... FOR UPDATE` inside a transaction.
    - SQLite: process mutex + `BEGIN IMMEDIATE` write transaction.
    """
    try:
        raw_val = float(bid_amount)
    except (ValueError, TypeError):
        return False, "Invalid bid amount format."

    if not math.isfinite(raw_val) or raw_val <= 0:
        return False, "Bid amount must be a finite positive number."

    bid_val = round(raw_val, 2)

    conn = get_db_connection()
    try:
        conn.begin_write()
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, lot_code, product_name, starting_price, min_increment,
                       current_highest_bid, current_highest_bidder_id, highest_bidder_user_id,
                       start_time, end_time, status, fpo_id
                FROM auctions
                WHERE id = %s FOR UPDATE
                """,
                (auction_id,),
            )
            auction = cursor.fetchone()

            if not auction:
                conn.rollback()
                return False, "Auction session not found."

            if auction["status"] != "active":
                conn.rollback()
                return False, f"Auction is currently {auction['status']}. Bids can only be placed on active sessions."

            now = datetime.now()
            start_time = to_datetime(auction["start_time"])
            end_time = to_datetime(auction["end_time"])

            if now < start_time:
                conn.rollback()
                return False, "Auction has not started yet."

            if now > end_time:
                cursor.execute("UPDATE auctions SET status = 'ended', updated_at = %s WHERE id = %s", (now, auction_id))
                conn.commit()
                return False, "Auction countdown has reached zero. Bidding is closed."

            current_highest = float(auction["current_highest_bid"])
            min_inc = float(auction["min_increment"])
            starting_price = float(auction["starting_price"])

            has_prior_bid = (
                auction.get("highest_bidder_user_id") is not None
                or auction.get("current_highest_bidder_id") is not None
            )

            if not has_prior_bid:
                if bid_val < starting_price:
                    conn.rollback()
                    return False, f"Initial bid must be at least the starting floor price of ₹{starting_price:.2f}/kg."
            else:
                min_required = round(current_highest + min_inc, 2)
                if bid_val < min_required:
                    conn.rollback()
                    return False, (
                        f"Your bid of ₹{bid_val:.2f} is too low. Minimum required bid is "
                        f"₹{min_required:.2f}/kg (Current highest: ₹{current_highest:.2f} + Min increment: ₹{min_inc:.2f})."
                    )

            bidder = _resolve_bidder_in_tx(cursor, bidder_user_id)
            if not bidder:
                conn.rollback()
                return False, "Authorized distributor or wholesaler profile not found."

            code = bidder.get("code") or ""
            code_suffix = code.split("-")[-1] if "-" in code else str(bidder_user_id)
            bidder_tag = f"Bidder #{code_suffix}"

            cursor.execute(
                """
                INSERT INTO bids (auction_id, distributor_id, bidder_user_id, bidder_tag, bid_amount, bid_time)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (auction_id, bidder["profile_id"], bidder_user_id, bidder_tag, bid_val, now),
            )
            bid_id = cursor.lastrowid

            cursor.execute(
                """
                UPDATE auctions
                SET current_highest_bid = %s,
                    current_highest_bidder_id = %s,
                    highest_bidder_user_id = %s,
                    updated_at = %s
                WHERE id = %s
                """,
                (bid_val, bidder["profile_id"], bidder_user_id, now, auction_id),
            )

            prev_user_id = auction.get("highest_bidder_user_id")
            if not prev_user_id and auction.get("current_highest_bidder_id"):
                cursor.execute(
                    "SELECT user_id FROM distributors WHERE id = %s",
                    (auction["current_highest_bidder_id"],),
                )
                prev_row = cursor.fetchone()
                prev_user_id = prev_row["user_id"] if prev_row else None

            if prev_user_id and prev_user_id != bidder_user_id:
                cursor.execute(
                    """
                    INSERT INTO notifications (user_id, title, message, type)
                    VALUES (%s, 'Outbid Alert', %s, 'outbid')
                    """,
                    (
                        prev_user_id,
                        f"You have been outbid on {auction['product_name']} (Lot #{auction['lot_code']}). New highest bid: ₹{bid_val:.2f}/kg.",
                    ),
                )

            conn.commit()

            cursor.execute(
                """
                SELECT id, bidder_tag, bid_amount, DATE_FORMAT(bid_time, '%%h:%%i %%p') AS formatted_time
                FROM bids
                WHERE auction_id = %s
                ORDER BY bid_amount DESC, id DESC
                LIMIT 8
                """,
                (auction_id,),
            )
            recent_bids = cursor.fetchall()
            for b in recent_bids:
                b["bid_amount"] = float(b["bid_amount"])

            cursor.execute(
                "SELECT COUNT(DISTINCT COALESCE(bidder_user_id, distributor_id)) AS total_bidders, COUNT(*) AS total_bids FROM bids WHERE auction_id = %s",
                (auction_id,),
            )
            stats = cursor.fetchone()

            time_left = max(0, int((end_time - now).total_seconds()))

            event_payload = {
                "type": "new_bid",
                "auction_id": auction_id,
                "lot_code": auction["lot_code"],
                "highest_bid": bid_val,
                "amount": bid_val,
                "highest_bidder_tag": bidder_tag,
                "bidder_name": bidder_tag,
                "highest_bidder_id": bidder_user_id,
                "time_remaining_seconds": time_left,
                "total_bidders": stats["total_bidders"] if stats else 1,
                "total_bids": stats["total_bids"] if stats else 1,
                "recent_bids": recent_bids,
                "timestamp": now.strftime("%I:%M %p"),
            }

            broadcaster.broadcast_bid(auction_id, event_payload)

            return True, {
                "message": f"Bid of ₹{bid_val:.2f}/kg placed successfully!",
                "bid_id": bid_id,
                "current_highest_bid": bid_val,
                "bidder_tag": bidder_tag,
            }

    except Exception:
        conn.rollback()
        logger.exception("Error placing bid on auction %s", auction_id)
        return False, "Failed to process bid transaction."
    finally:
        conn.close()


def finalize_auction(auction_id):
    """
    Idempotently concludes an auction session and records a pending-payment settlement order
    for the winning bidder (payment confirmation happens separately).
    """
    conn = get_db_connection()
    try:
        conn.begin_write()
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, lot_code, product_name, quantity, unit, current_highest_bid,
                       current_highest_bidder_id, highest_bidder_user_id,
                       fpo_id, status, winner_id, winner_user_id, end_time
                FROM auctions
                WHERE id = %s FOR UPDATE
                """,
                (auction_id,),
            )
            auction = cursor.fetchone()

            if not auction:
                conn.rollback()
                return False, "Auction not found."

            if auction["status"] == "ended":
                cursor.execute("SELECT order_code FROM orders WHERE auction_id = %s", (auction_id,))
                existing_order = cursor.fetchone()
                conn.rollback()
                return True, {
                    "message": "Auction is already concluded.",
                    "already_concluded": True,
                    "winner_id": auction.get("winner_id"),
                    "winner_user_id": auction.get("winner_user_id"),
                    "winning_rate": float(auction["current_highest_bid"]),
                    "order_code": existing_order["order_code"] if existing_order else None,
                }

            winner_profile_id = auction.get("current_highest_bidder_id")
            winner_user_id = auction.get("highest_bidder_user_id")

            # Resolve user_id when legacy rows only populated distributor_id
            if winner_profile_id and not winner_user_id:
                cursor.execute("SELECT user_id FROM distributors WHERE id = %s", (winner_profile_id,))
                d_row = cursor.fetchone()
                if d_row:
                    winner_user_id = d_row["user_id"]

            if not winner_user_id and not winner_profile_id:
                cursor.execute(
                    "UPDATE auctions SET status = 'ended', updated_at = %s WHERE id = %s",
                    (datetime.now(), auction_id),
                )
                conn.commit()
                broadcaster.broadcast_bid(
                    auction_id,
                    {"type": "auction_ended", "auction_id": auction_id, "status": "closed", "winner_id": None},
                )
                return True, {"message": "Auction ended with no bids placed.", "winner_id": None}

            qty = float(auction["quantity"])
            rate = float(auction["current_highest_bid"])
            total_amt = round(qty * rate, 2)
            order_code = f"ORD-{auction['lot_code']}"

            cursor.execute(
                """
                UPDATE auctions
                SET status = 'ended',
                    winner_id = %s,
                    winner_user_id = %s,
                    updated_at = %s
                WHERE id = %s
                """,
                (winner_profile_id, winner_user_id, datetime.now(), auction_id),
            )

            cursor.execute("SELECT id, order_code FROM orders WHERE auction_id = %s", (auction_id,))
            existing_order = cursor.fetchone()
            if existing_order:
                order_code = existing_order["order_code"]
            else:
                # Only populate distributor_id FK if winner holds a distributors profile
                dist_fk = None
                if winner_user_id:
                    cursor.execute("SELECT id FROM distributors WHERE user_id = %s", (winner_user_id,))
                    dist_row = cursor.fetchone()
                    if dist_row:
                        dist_fk = dist_row["id"]

                cursor.execute(
                    """
                    INSERT INTO orders
                    (order_code, user_id, auction_id, distributor_id, fpo_id, product_name, quantity, unit, price_per_unit, total_amount, status, payment_status)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'pending_payment', 'awaiting_payment')
                    """,
                    (
                        order_code,
                        winner_user_id,
                        auction_id,
                        dist_fk,
                        auction["fpo_id"],
                        auction["product_name"],
                        qty,
                        auction["unit"],
                        rate,
                        total_amt,
                    ),
                )

            if winner_user_id:
                cursor.execute(
                    """
                    INSERT INTO notifications (user_id, title, message, type)
                    VALUES (%s, 'Auction Won - Payment Pending', %s, 'auction_won')
                    """,
                    (
                        winner_user_id,
                        f"You won Lot #{auction['lot_code']} ({auction['product_name']}) at ₹{rate:.2f}/kg. Order #{order_code} (₹{total_amt:,.2f}) is awaiting payment confirmation.",
                    ),
                )

            cursor.execute("SELECT user_id FROM fpos WHERE id = %s", (auction["fpo_id"],))
            fpo_row = cursor.fetchone()
            if fpo_row:
                cursor.execute(
                    """
                    INSERT INTO notifications (user_id, title, message, type)
                    VALUES (%s, 'Auction Concluded', %s, 'info')
                    """,
                    (
                        fpo_row["user_id"],
                        f"Lot #{auction['lot_code']} concluded at ₹{rate:.2f}/kg (Order #{order_code}, awaiting buyer payment confirmation).",
                    ),
                )

            conn.commit()

            broadcaster.broadcast_bid(
                auction_id,
                {
                    "type": "auction_ended",
                    "auction_id": auction_id,
                    "status": "closed",
                    "winner_id": winner_profile_id,
                    "winner_user_id": winner_user_id,
                    "winning_rate": rate,
                    "final_price": rate,
                    "order_code": order_code,
                },
            )

            return True, {
                "message": "Auction successfully concluded. Settlement order created (awaiting payment confirmation).",
                "winner_id": winner_profile_id,
                "winner_user_id": winner_user_id,
                "winning_rate": rate,
                "order_code": order_code,
                "payment_status": "awaiting_payment",
            }

    except Exception:
        conn.rollback()
        logger.exception("Failed to finalize auction %s", auction_id)
        return False, "Failed to finalize auction."
    finally:
        conn.close()
