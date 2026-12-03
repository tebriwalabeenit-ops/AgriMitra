import logging
from flask import Blueprint, jsonify, request
from database.db import execute_db, get_db_connection, query_db
from utils.auth import (
    get_current_user,
    hash_password,
    login_required,
    login_user,
    logout_user,
    verify_password,
)

logger = logging.getLogger("agrimitra.auth")

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")

DASHBOARD_MAP = {
    "farmer": "AgriMitra-Farmer/farmer/dashboard.html",
    "fpo": "fpo-dashboard.html",
    "buyer": "buyer-dashboard.html",
    "wholesaler": "wholesaler-dashboard.html",
    "distributor": "Agrimitra(wholesaler and distributer)/distributor-dashboard.html",
    "delivery_agent": "delivery-dashboard.html",
}

ALLOWED_LANGUAGES = {"en", "hi", "ta", "ml", "kn", "mr", "bn"}


def _fetch_role_profile(user):
    role = user["role"]
    uid = user["id"]
    if role == "farmer":
        return query_db("SELECT id, kisan_id, farm_location FROM farmers WHERE user_id = %s", (uid,), one=True) or {}
    if role == "fpo":
        return query_db("SELECT id, fpo_code, fpo_name FROM fpos WHERE user_id = %s", (uid,), one=True) or {}
    if role == "buyer":
        return query_db("SELECT id, buyer_code, delivery_address, pincode FROM buyers WHERE user_id = %s", (uid,), one=True) or {}
    if role == "wholesaler":
        return query_db("SELECT id, wholesaler_code, business_name, license_no FROM wholesalers WHERE user_id = %s", (uid,), one=True) or {}
    if role == "distributor":
        return query_db("SELECT id, distributor_code, business_name, business_type FROM distributors WHERE user_id = %s", (uid,), one=True) or {}
    if role == "delivery_agent":
        return query_db("SELECT id, agent_code, vehicle_type, vehicle_number FROM delivery_agents WHERE user_id = %s", (uid,), one=True) or {}
    return {}


@auth_bp.route("/register", methods=["POST"])
def register():
    data = request.get_json(silent=True) or request.form

    phone = (data.get("phone") or "").strip()
    password = (data.get("password") or "").strip()
    full_name = (data.get("full_name") or data.get("name") or "").strip()
    role = (data.get("role") or "farmer").strip().lower()

    email = (data.get("email") or "").strip().lower() or None
    state = (data.get("state") or "").strip() or None
    district = (data.get("district") or "").strip() or None

    preferred_language = (data.get("preferred_language") or "en").strip().lower()
    if preferred_language not in ALLOWED_LANGUAGES:
        preferred_language = "en"

    phone_clean = "".join(filter(str.isdigit, phone))
    if len(phone_clean) == 10:
        pass
    elif len(phone_clean) == 12 and phone_clean.startswith("91"):
        phone_clean = phone_clean[2:]
    else:
        return jsonify({"success": False, "message": "A valid 10-digit phone number is required."}), 400

    if not password or len(password) < 6:
        return jsonify({"success": False, "message": "Password must be at least 6 characters."}), 400

    if not full_name:
        return jsonify({"success": False, "message": "Full name / business name is required."}), 400

    if role == "delivery":
        role = "delivery_agent"

    valid_roles = {"farmer", "fpo", "buyer", "wholesaler", "distributor", "delivery_agent"}
    if role not in valid_roles:
        return jsonify({"success": False, "message": f"Invalid role: {role}"}), 400

    existing_phone = query_db("SELECT id FROM users WHERE phone = %s", (phone_clean,), one=True)
    if existing_phone:
        return jsonify({"success": False, "message": "An account with this phone number already exists. Please log in."}), 409

    if email:
        existing_email = query_db("SELECT id FROM users WHERE LOWER(email) = %s", (email,), one=True)
        if existing_email:
            return jsonify({"success": False, "message": "An account with this email already exists. Please log in."}), 409

    pwd_hash = hash_password(password)

    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO users (phone, password_hash, role, full_name, email, state, district, preferred_language)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (phone_clean, pwd_hash, role, full_name, email, state, district, preferred_language),
            )
            user_id = cursor.lastrowid

            loc_str = ", ".join([p for p in (district, state) if p]) or None

            if role == "farmer":
                kisan_id = f"FM-{user_id + 98000}"
                primary_crops = (data.get("primary_crops") or "").strip() or None
                cursor.execute(
                    """
                    INSERT INTO farmers (user_id, kisan_id, farm_location, primary_crops)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (user_id, kisan_id, loc_str, primary_crops),
                )
            elif role == "fpo":
                fpo_code = f"FPO-{user_id + 400}"
                reg_no = (data.get("reg_number") or "").strip() or f"FPO #{fpo_code}"
                cursor.execute(
                    """
                    INSERT INTO fpos (user_id, fpo_code, fpo_name, reg_number, warehouse_location)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (user_id, fpo_code, full_name, reg_no, loc_str),
                )
            elif role == "buyer":
                buyer_code = f"BYR-{user_id + 100}"
                address = (data.get("address") or data.get("delivery_address") or "").strip() or loc_str or "Registered Buyer Address"
                pincode = (data.get("pincode") or "122001").strip()
                cursor.execute(
                    """
                    INSERT INTO buyers (user_id, buyer_code, delivery_address, pincode)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (user_id, buyer_code, address, pincode),
                )
            elif role == "wholesaler":
                wholesaler_code = f"WS-{user_id + 200}"
                license_no = (data.get("license_no") or "MANDI-GEN-01").strip()
                cursor.execute(
                    """
                    INSERT INTO wholesalers (user_id, wholesaler_code, business_name, license_no, city)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (user_id, wholesaler_code, full_name, license_no, district or state or "Delhi"),
                )
            elif role == "distributor":
                dist_code = f"DST-{user_id + 300}"
                business_type = (data.get("business_type") or "Regional Wholesaler").strip()
                storage_cap = (data.get("storage_capacity") or "100 Tonnes").strip()
                cursor.execute(
                    """
                    INSERT INTO distributors (user_id, distributor_code, business_name, business_type, city, storage_capacity)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (user_id, dist_code, full_name, business_type, district or state or "Pune", storage_cap),
                )
            elif role == "delivery_agent":
                agent_code = f"AM-DA-{user_id + 1000}"
                vehicle_type = (data.get("vehicle_type") or "Tata Ace (1.5 Ton)").strip()
                vehicle_number = (data.get("vehicle_number") or "Registered Vehicle").strip()
                cursor.execute(
                    """
                    INSERT INTO delivery_agents (user_id, agent_code, vehicle_type, vehicle_number)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (user_id, agent_code, vehicle_type, vehicle_number),
                )

            conn.commit()

        user_record = {
            "id": user_id,
            "phone": phone_clean,
            "role": role,
            "full_name": full_name,
            "preferred_language": preferred_language,
        }
        login_user(user_record)

        return (
            jsonify(
                {
                    "success": True,
                    "message": "Account created successfully.",
                    "redirect_url": DASHBOARD_MAP.get(role, "index.html"),
                    "user": {
                        "id": user_id,
                        "phone": phone_clean,
                        "role": role,
                        "full_name": full_name,
                        "preferred_language": preferred_language,
                        "profile": _fetch_role_profile(user_record),
                    },
                }
            ),
            201,
        )

    except Exception:
        conn.rollback()
        logger.exception("Registration failed")
        return jsonify({"success": False, "message": "Registration failed. Please verify your details and try again."}), 500
    finally:
        conn.close()


@auth_bp.route("/login", methods=["POST"])
def login():
    data = request.get_json(silent=True) or request.form

    phone_or_email = (data.get("phone") or "").strip()
    password = (data.get("password") or "").strip()
    role_requested = (data.get("role") or "").strip().lower()

    if not phone_or_email or not password:
        return jsonify({"success": False, "message": "Phone number and password are required."}), 400

    if "@" in phone_or_email:
        user = query_db(
            """
            SELECT id, phone, password_hash, role, full_name, email, state, district, preferred_language
            FROM users WHERE LOWER(email) = %s
            """,
            (phone_or_email.lower(),),
            one=True,
        )
    else:
        phone_clean = "".join(filter(str.isdigit, phone_or_email))
        if len(phone_clean) >= 10:
            phone_clean = phone_clean[-10:]
        user = query_db(
            """
            SELECT id, phone, password_hash, role, full_name, email, state, district, preferred_language
            FROM users WHERE phone = %s
            """,
            (phone_clean,),
            one=True,
        )

    if not user or not verify_password(password, user["password_hash"]):
        return jsonify({"success": False, "message": "Invalid phone number or password."}), 401

    if role_requested:
        if role_requested == "delivery":
            role_requested = "delivery_agent"

        if user["role"] != role_requested:
            return (
                jsonify(
                    {
                        "success": False,
                        "message": f"This account is registered as a {user['role'].replace('_', ' ').title()}, not as a {role_requested.replace('_', ' ').title()}.",
                    }
                ),
                403,
            )

    incoming_lang = (data.get("preferred_language") or "").strip().lower()
    if incoming_lang in ALLOWED_LANGUAGES:
        try:
            execute_db("UPDATE users SET preferred_language = %s WHERE id = %s", (incoming_lang, user["id"]))
            user["preferred_language"] = incoming_lang
        except Exception:
            logger.warning("Failed to update preferred_language during login", exc_info=True)

    login_user(user)
    profile_info = _fetch_role_profile(user)
    redirect_target = DASHBOARD_MAP.get(user["role"], "index.html")

    return jsonify(
        {
            "success": True,
            "message": "Login successful.",
            "redirect_url": redirect_target,
            "user": {
                "id": user["id"],
                "phone": user["phone"],
                "role": user["role"],
                "full_name": user["full_name"],
                "state": user.get("state"),
                "district": user.get("district"),
                "preferred_language": user.get("preferred_language") or "en",
                "profile": profile_info,
            },
        }
    )


@auth_bp.route("/change-password", methods=["POST"])
@login_required
def change_password():
    """Allows an authenticated user to rotate their password securely."""
    data = request.get_json(silent=True) or request.form
    current_password = (data.get("current_password") or "").strip()
    new_password = (data.get("new_password") or "").strip()

    if not current_password or not new_password:
        return jsonify({"success": False, "message": "Current password and new password are required."}), 400
    if len(new_password) < 6:
        return jsonify({"success": False, "message": "New password must be at least 6 characters."}), 400

    session_user = get_current_user()
    user = query_db("SELECT id, password_hash FROM users WHERE id = %s", (session_user["id"],), one=True)
    if not user or not verify_password(current_password, user["password_hash"]):
        return jsonify({"success": False, "message": "Current password is incorrect."}), 401

    new_hash = hash_password(new_password)
    execute_db("UPDATE users SET password_hash = %s WHERE id = %s", (new_hash, session_user["id"]))
    return jsonify({"success": True, "message": "Password updated successfully."})


@auth_bp.route("/language", methods=["POST"])
def update_language():
    """Update preferred language for active session user or stateless UI preference."""
    data = request.get_json(silent=True) or request.form
    pref_lang = (data.get("preferred_language") or "en").strip().lower()
    if pref_lang not in ALLOWED_LANGUAGES:
        return jsonify({"success": False, "message": "Unsupported language."}), 400

    user = get_current_user()
    if user and user.get("id"):
        execute_db("UPDATE users SET preferred_language = %s WHERE id = %s", (pref_lang, user["id"]))
    return jsonify({"success": True, "preferred_language": pref_lang})


@auth_bp.route("/logout", methods=["POST", "GET"])
def logout():
    logout_user()
    return jsonify({"success": True, "message": "Logged out successfully.", "redirect_url": "index.html"})


@auth_bp.route("/me", methods=["GET"])
def me():
    user = get_current_user()
    if not user:
        return jsonify({"success": False, "authenticated": False, "user": None})

    profile_info = _fetch_role_profile(user)
    return jsonify(
        {
            "success": True,
            "authenticated": True,
            "user": {
                "id": user["id"],
                "phone": user["phone"],
                "role": user["role"],
                "full_name": user["full_name"],
                "state": user.get("state"),
                "district": user.get("district"),
                "preferred_language": user.get("preferred_language") or "en",
                "profile": profile_info,
            },
        }
    )
