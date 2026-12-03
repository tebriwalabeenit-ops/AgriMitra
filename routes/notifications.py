from flask import Blueprint, jsonify
from database.db import execute_db, query_db
from utils.auth import get_current_user, login_required

notif_bp = Blueprint("notifications", __name__, url_prefix="/api/notifications")


@notif_bp.route("", methods=["GET"])
@login_required
def get_notifications():
    user = get_current_user()
    notifs = query_db(
        """
        SELECT id, title, message, type, is_read, DATE_FORMAT(created_at, '%%d %%b %%h:%%i %%p') AS formatted_time
        FROM notifications
        WHERE user_id = %s
        ORDER BY is_read ASC, id DESC
        LIMIT 20
        """,
        (user["id"],),
    )

    unread_count = sum(1 for n in notifs if not n["is_read"])
    return jsonify(
        {
            "success": True,
            "notifications": notifs,
            "unread_count": unread_count,
        }
    )


@notif_bp.route("/<int:notif_id>/read", methods=["PUT", "POST"])
@login_required
def mark_read(notif_id):
    user = get_current_user()
    existing = query_db("SELECT id, user_id FROM notifications WHERE id = %s", (notif_id,), one=True)
    if not existing:
        return jsonify({"success": False, "message": "Notification not found."}), 404
    if existing["user_id"] != user["id"]:
        return jsonify({"success": False, "message": "Access denied."}), 403

    execute_db("UPDATE notifications SET is_read = 1 WHERE id = %s AND user_id = %s", (notif_id, user["id"]))
    return jsonify({"success": True, "message": "Notification marked as read."})
