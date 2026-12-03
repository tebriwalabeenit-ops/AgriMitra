import logging
import math
from datetime import datetime
from database.db import get_db_connection

logger = logging.getLogger("agrimitra.delivery")

ALLOWED_STATUS_TRANSITIONS = {
    "accepted": {"in_transit"},
    "in_transit": {"delivered"},
    "delivered": set(),
}


def accept_requirement(req_id, agent_id):
    """
    Atomically claims a pending delivery requirement for `agent_id`.
    Prevents concurrent double-claims using `BEGIN IMMEDIATE` (SQLite) / `FOR UPDATE` (MySQL)
    paired with conditional `WHERE status = 'pending' AND delivery_agent_id IS NULL`.
    """
    conn = get_db_connection()
    try:
        conn.begin_write()
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, req_code, crop_name, quantity, unit, status, farmer_id, delivery_agent_id
                FROM farmer_requirements
                WHERE id = %s FOR UPDATE
                """,
                (req_id,),
            )
            req = cursor.fetchone()

            if not req:
                conn.rollback()
                return False, "Delivery requirement not found.", 404

            if req["status"] != "pending" or req["delivery_agent_id"] is not None:
                conn.rollback()
                return False, f"Requirement #{req['req_code']} is already {req['status']} and cannot be accepted.", 409

            now = datetime.now()
            cursor.execute(
                """
                UPDATE farmer_requirements
                SET status = 'accepted',
                    delivery_agent_id = %s,
                    accepted_at = %s
                WHERE id = %s AND status = 'pending' AND delivery_agent_id IS NULL
                """,
                (agent_id, now, req_id),
            )
            if cursor.rowcount == 0:
                conn.rollback()
                return False, "This requirement has already been claimed by another delivery agent.", 409

            cursor.execute(
                """
                SELECT da.user_id AS agent_user_id, da.agent_code, da.vehicle_type, u.full_name
                FROM delivery_agents da
                JOIN users u ON da.user_id = u.id
                WHERE da.id = %s
                """,
                (agent_id,),
            )
            agent = cursor.fetchone()
            agent_name = agent["full_name"] if agent else "Delivery Agent"
            vehicle = agent.get("vehicle_type", "Vehicle") if agent else "Vehicle"

            cursor.execute("SELECT user_id FROM farmers WHERE id = %s", (req["farmer_id"],))
            farmer = cursor.fetchone()
            if farmer:
                cursor.execute(
                    """
                    INSERT INTO notifications (user_id, title, message, type)
                    VALUES (%s, 'Delivery Agent Assigned', %s, 'delivery_assigned')
                    """,
                    (
                        farmer["user_id"],
                        f"Agent {agent_name} ({vehicle}) accepted requirement #{req['req_code']} ({req['quantity']} {req['unit']} {req['crop_name']}).",
                    ),
                )

            if agent:
                cursor.execute(
                    """
                    INSERT INTO notifications (user_id, title, message, type)
                    VALUES (%s, 'Delivery Claimed', %s, 'info')
                    """,
                    (
                        agent["agent_user_id"],
                        f"You claimed delivery #{req['req_code']} ({req['crop_name']}).",
                    ),
                )

            conn.commit()
            return True, {
                "message": f"Delivery requirement #{req['req_code']} successfully assigned to you!",
                "req_code": req["req_code"],
                "status": "accepted",
                "assigned_agent": agent_name,
            }, 200

    except Exception:
        conn.rollback()
        logger.exception("Failed to accept delivery requirement %s", req_id)
        return False, "Failed to accept requirement.", 500
    finally:
        conn.close()


def update_delivery_status(req_id, agent_id, new_status):
    """Enforces sequential delivery transitions: accepted -> in_transit -> delivered."""
    if new_status not in ("in_transit", "delivered"):
        return False, "Invalid status. Must be 'in_transit' or 'delivered'.", 400

    conn = get_db_connection()
    try:
        conn.begin_write()
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, req_code, crop_name, farmer_id, delivery_agent_id, status
                FROM farmer_requirements
                WHERE id = %s FOR UPDATE
                """,
                (req_id,),
            )
            req = cursor.fetchone()

            if not req:
                conn.rollback()
                return False, "Requirement not found.", 404

            if req["delivery_agent_id"] != agent_id:
                conn.rollback()
                return False, "Unauthorized. You are not the assigned delivery agent for this requirement.", 403

            current_status = req["status"]
            allowed_next = ALLOWED_STATUS_TRANSITIONS.get(current_status, set())
            if new_status not in allowed_next:
                conn.rollback()
                return (
                    False,
                    f"Invalid status transition from '{current_status}' to '{new_status}'.",
                    400,
                )

            now = datetime.now()
            if new_status == "delivered":
                cursor.execute(
                    """
                    UPDATE farmer_requirements
                    SET status = %s, delivered_at = %s
                    WHERE id = %s AND delivery_agent_id = %s
                    """,
                    (new_status, now, req_id, agent_id),
                )
            else:
                cursor.execute(
                    """
                    UPDATE farmer_requirements
                    SET status = %s
                    WHERE id = %s AND delivery_agent_id = %s
                    """,
                    (new_status, req_id, agent_id),
                )

            cursor.execute("SELECT user_id FROM farmers WHERE id = %s", (req["farmer_id"],))
            farmer = cursor.fetchone()
            if farmer:
                status_title = "Crop In Transit" if new_status == "in_transit" else "Crop Delivered Successfully"
                cursor.execute(
                    """
                    INSERT INTO notifications (user_id, title, message, type)
                    VALUES (%s, %s, %s, 'delivery_update')
                    """,
                    (
                        farmer["user_id"],
                        status_title,
                        f"Status of your {req['crop_name']} shipment #{req['req_code']} updated to: {new_status.replace('_', ' ').title()}.",
                    ),
                )

            cursor.execute("SELECT user_id FROM delivery_agents WHERE id = %s", (agent_id,))
            agent = cursor.fetchone()
            if agent:
                cursor.execute(
                    """
                    INSERT INTO notifications (user_id, title, message, type)
                    VALUES (%s, 'Delivery Status Updated', %s, 'info')
                    """,
                    (
                        agent["user_id"],
                        f"Shipment #{req['req_code']} updated to {new_status.replace('_', ' ').title()}.",
                    ),
                )

            conn.commit()
            return True, {
                "message": f"Status updated to {new_status}.",
                "status": new_status,
                "req_code": req["req_code"],
            }, 200

    except Exception:
        conn.rollback()
        logger.exception("Failed to update status on requirement %s", req_id)
        return False, "Failed to update delivery status.", 500
    finally:
        conn.close()


def update_agent_location(agent_id, lat, lng, speed=0.0, heading="Unknown"):
    """Validates GPS bounds cleanly and persists agent telemetry in the database."""
    try:
        lat_val = float(lat)
        lng_val = float(lng)
        speed_val = float(speed if speed is not None else 0.0)
    except (ValueError, TypeError):
        return False, "Invalid numeric coordinate or speed values."

    if not (math.isfinite(lat_val) and math.isfinite(lng_val) and math.isfinite(speed_val)):
        return False, "Coordinates and speed must be finite numbers."
    if not (-90.0 <= lat_val <= 90.0 and -180.0 <= lng_val <= 180.0):
        return False, "Coordinates out of valid GPS bounds (-90..90 lat, -180..180 lng)."
    if speed_val < 0 or speed_val > 250:
        return False, "Speed must be between 0 and 250 km/h."

    now = datetime.now()
    conn = get_db_connection()
    try:
        conn.begin_write()
        with conn.cursor() as cursor:
            if getattr(conn, "backend", None) == "sqlite":
                cursor.execute(
                    """
                    INSERT INTO delivery_agent_locations (agent_id, lat, lng, speed_kmh, heading, updated_at)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT(agent_id) DO UPDATE SET
                        lat = excluded.lat,
                        lng = excluded.lng,
                        speed_kmh = excluded.speed_kmh,
                        heading = excluded.heading,
                        updated_at = excluded.updated_at
                    """,
                    (agent_id, round(lat_val, 6), round(lng_val, 6), round(speed_val, 2), heading[:50], now),
                )
            else:
                cursor.execute(
                    """
                    INSERT INTO delivery_agent_locations (agent_id, lat, lng, speed_kmh, heading, updated_at)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        lat = VALUES(lat),
                        lng = VALUES(lng),
                        speed_kmh = VALUES(speed_kmh),
                        heading = VALUES(heading),
                        updated_at = VALUES(updated_at)
                    """,
                    (agent_id, round(lat_val, 6), round(lng_val, 6), round(speed_val, 2), heading[:50], now),
                )
        conn.commit()
    except Exception:
        conn.rollback()
        logger.exception("Failed saving telemetry for agent %s", agent_id)
        return False, "Could not update location telemetry."
    finally:
        conn.close()

    return True, {
        "lat": round(lat_val, 6),
        "lng": round(lng_val, 6),
        "speed_kmh": round(speed_val, 2),
        "heading": heading[:50],
        "last_updated": now.strftime("%I:%M %p"),
        "is_live_gps": True,
    }


def get_delivery_route(agent_id):
    """
    Returns route summary built strictly from the agent's real assigned deliveries
    and database-persisted telemetry (explicitly marking missing live GPS).
    """
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT da.agent_code, da.vehicle_type, da.vehicle_number, u.full_name, u.phone
                FROM delivery_agents da
                JOIN users u ON da.user_id = u.id
                WHERE da.id = %s
                """,
                (agent_id,),
            )
            agent = cursor.fetchone()

            cursor.execute(
                """
                SELECT id, req_code, crop_name, quantity, unit, pickup_location,
                       destination_location, pickup_window, trip_distance_km, compensation, status
                FROM farmer_requirements
                WHERE delivery_agent_id = %s AND status IN ('accepted', 'in_transit')
                ORDER BY id ASC
                """,
                (agent_id,),
            )
            active_reqs = cursor.fetchall()

            cursor.execute(
                "SELECT lat, lng, speed_kmh, heading, updated_at FROM delivery_agent_locations WHERE agent_id = %s",
                (agent_id,),
            )
            loc = cursor.fetchone()
    finally:
        conn.close()

    total_distance = round(sum(float(r.get("trip_distance_km") or 0.0) for r in active_reqs), 1)
    waypoints = []
    for idx, req in enumerate(active_reqs, start=1):
        req["quantity"] = float(req["quantity"])
        req["trip_distance_km"] = float(req.get("trip_distance_km") or 0.0)
        req["compensation"] = float(req.get("compensation") or 0.0)
        waypoints.append(
            {
                "stop_number": idx,
                "req_id": req["id"],
                "req_code": req["req_code"],
                "name": f"{req['pickup_location']} → {req['destination_location']}",
                "type": "current" if idx == 1 else "destination",
                "status": req["status"],
                "details": f"{req['quantity']} {req['unit']} {req['crop_name']}",
                "distance_km": req["trip_distance_km"],
                "time_label": req.get("pickup_window") or "Scheduled",
            }
        )

    telemetry = None
    has_live_gps = False
    if loc:
        has_live_gps = True
        telemetry = {
            "lat": float(loc["lat"]),
            "lng": float(loc["lng"]),
            "speed_kmh": float(loc["speed_kmh"] or 0.0),
            "heading": loc.get("heading") or "Unknown",
            "last_updated": str(loc.get("updated_at") or ""),
            "is_live_gps": True,
        }

    return {
        "success": True,
        "has_live_gps": has_live_gps,
        "corridor": {
            "name": "Assigned Delivery Route" if active_reqs else "No Active Deliveries",
            "total_distance_km": total_distance,
            "total_stops": len(waypoints),
            "status": "Active" if active_reqs else "Idle",
        },
        "vehicle": {
            "agent_name": agent["full_name"] if agent else "",
            "agent_code": agent["agent_code"] if agent else "",
            "vehicle_type": agent["vehicle_type"] if agent else "",
            "vehicle_number": agent["vehicle_number"] if agent else "",
            "telemetry": telemetry,
        },
        "waypoints": waypoints,
        "active_requirements": active_reqs,
    }
