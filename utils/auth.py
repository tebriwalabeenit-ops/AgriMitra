from functools import wraps
from flask import jsonify, session
from werkzeug.security import check_password_hash, generate_password_hash

from database.db import query_db


def hash_password(password):
    return generate_password_hash(password)


def verify_password(password, password_hash):
    """Strictly verifies password against stored cryptographic hash."""
    if not password or not password_hash:
        return False
    try:
        return check_password_hash(password_hash, password)
    except Exception:
        return False


def login_user(user):
    """Establishes a fresh, signed server-side session for the authenticated user."""
    session.clear()
    session.permanent = True
    session["user_id"] = user["id"]
    session["role"] = user["role"]
    session["phone"] = user["phone"]
    session["full_name"] = user["full_name"]


def logout_user():
    session.clear()


def get_current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    user = query_db(
        "SELECT id, phone, role, full_name, email, state, district, preferred_language FROM users WHERE id = %s",
        (user_id,),
        one=True,
    )
    if not user:
        session.clear()
        return None
    return user


def login_required(f):
    """Decorator requiring a verified authenticated user session."""

    @wraps(f)
    def decorated_function(*args, **kwargs):
        user = get_current_user()
        if not user:
            return (
                jsonify(
                    {
                        "success": False,
                        "message": "Authentication required. Please sign in.",
                    }
                ),
                401,
            )
        return f(*args, **kwargs)

    return decorated_function


def role_required(allowed_roles):
    """Decorator restricting route to verified users holding one of `allowed_roles`."""

    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            user = get_current_user()
            if not user:
                return (
                    jsonify(
                        {
                            "success": False,
                            "message": "Authentication required. Please sign in.",
                        }
                    ),
                    401,
                )

            user_role = user.get("role")
            if user_role not in allowed_roles:
                return (
                    jsonify(
                        {
                            "success": False,
                            "message": "Access denied for your account role.",
                        }
                    ),
                    403,
                )
            return f(*args, **kwargs)

        return decorated_function

    return decorator
