import logging
import os
from flask import Flask, abort, jsonify, request, send_from_directory

from config import Config, get_config

logger = logging.getLogger("agrimitra")

ALLOWED_STATIC_EXTENSIONS = {
    ".html",
    ".htm",
    ".css",
    ".js",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".svg",
    ".ico",
    ".mp4",
    ".webm",
    ".woff",
    ".woff2",
    ".ttf",
    ".json",
    ".map",
}

BLOCKED_TOP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "env",
    "__pycache__",
    "database",
    "routes",
    "services",
    "utils",
    "scratch",
}

BLOCKED_FILENAMES = {
    ".env",
    ".env.example",
    ".gitignore",
    "app.py",
    "config.py",
    "models.py",
    "requirements.txt",
}


def _is_safe_static_target(rel_path):
    normalized = rel_path.replace("\\", "/").lstrip("/")
    if not normalized or ".." in normalized.split("/"):
        return False
    parts = [p for p in normalized.split("/") if p]
    if not parts:
        return False
    if parts[0].lower() in BLOCKED_TOP_DIRS:
        return False
    if any(part.startswith(".") for part in parts):
        return False
    base = parts[-1].lower()
    if base in BLOCKED_FILENAMES:
        return False
    _, ext = os.path.splitext(base)
    if ext and ext.lower() not in ALLOWED_STATIC_EXTENSIONS:
        return False
    return True


def create_app(config_name=None):
    cfg = get_config(config_name)
    flask_app = Flask(__name__, static_folder=None)
    flask_app.config.from_object(cfg)

    from routes.auth import auth_bp
    from routes.farmer import farmer_bp
    from routes.fpo import fpo_bp
    from routes.auction import auction_bp
    from routes.delivery import delivery_bp
    from routes.notifications import notif_bp
    from routes.orders import orders_bp

    flask_app.register_blueprint(auth_bp)
    flask_app.register_blueprint(farmer_bp)
    flask_app.register_blueprint(fpo_bp)
    flask_app.register_blueprint(auction_bp)
    flask_app.register_blueprint(delivery_bp)
    flask_app.register_blueprint(notif_bp)
    flask_app.register_blueprint(orders_bp)

    def _is_allowed_origin(origin):
        if not origin:
            return False
        origin_clean = origin.strip().rstrip("/")
        if origin_clean in (flask_app.config.get("CORS_ALLOWED_ORIGINS") or []):
            return True
        # Same-origin match (host:port matches request.host_url)
        req_origin = request.host_url.rstrip("/")
        return origin_clean == req_origin

    @flask_app.after_request
    def apply_security_headers(response):
        origin = request.headers.get("Origin")
        if _is_allowed_origin(origin):
            response.headers["Access-Control-Allow-Origin"] = origin.strip().rstrip("/")
            response.headers["Access-Control-Allow-Credentials"] = "true"
            response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS"
            response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization, Accept"
            response.headers["Vary"] = "Origin"

        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "geolocation=(self), camera=()")

        if request.path.startswith("/api/") and not request.path.endswith("/stream"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @flask_app.route("/api/<path:subpath>", methods=["OPTIONS"])
    def options_preflight(subpath):
        origin = request.headers.get("Origin")
        if origin and not _is_allowed_origin(origin):
            return jsonify({"success": False, "message": "Origin not permitted."}), 403
        return jsonify({"success": True}), 200

    @flask_app.route("/")
    def index():
        return send_from_directory(flask_app.root_path, "index.html")

    @flask_app.route("/favicon.ico")
    def favicon():
        return send_from_directory(flask_app.root_path, "logo.png", mimetype="image/png")

    @flask_app.route("/<path:filename>")
    def serve_static(filename):
        if filename.startswith("api/"):
            abort(404)
        if not _is_safe_static_target(filename):
            abort(404)

        root_abs = os.path.abspath(flask_app.root_path)
        file_path = os.path.abspath(os.path.join(root_abs, filename))
        if not file_path.startswith(root_abs + os.sep):
            abort(404)

        if os.path.isfile(file_path):
            return send_from_directory(flask_app.root_path, filename)

        html_candidate = filename + ".html"
        if _is_safe_static_target(html_candidate) and os.path.isfile(file_path + ".html"):
            return send_from_directory(flask_app.root_path, html_candidate)

        abort(404)

    @flask_app.route("/api/health", methods=["GET"])
    def health():
        db_status = "connected"
        try:
            from database.db import query_db

            query_db("SELECT 1", one=True)
        except Exception:
            logger.exception("Health check database probe failed")
            db_status = "unavailable"

        status_code = 200 if db_status == "connected" else 503
        return (
            jsonify(
                {
                    "status": "online" if db_status == "connected" else "degraded",
                    "platform": "KrishiLink (AgriMitra)",
                    "database": db_status,
                }
            ),
            status_code,
        )

    @flask_app.errorhandler(404)
    def not_found(e):
        if request.path.startswith("/api/"):
            return jsonify({"success": False, "message": "API endpoint not found."}), 404
        return (
            "<!DOCTYPE html><html lang='en'><head><meta charset='UTF-8'><title>404 - Page Not Found | AgriMitra</title></head>"
            "<body style='font-family:system-ui,sans-serif;background:#F3E9D2;color:#231C14;padding:3rem;text-align:center;'>"
            "<h1>404 — Page Not Found</h1><p>The requested AgriMitra resource could not be found.</p>"
            "<p><a href='/' style='color:#1F5C33;font-weight:700;'>Return to AgriMitra Home</a></p></body></html>",
            404,
        )

    @flask_app.errorhandler(413)
    def payload_too_large(e):
        if request.path.startswith("/api/"):
            return jsonify({"success": False, "message": "Uploaded payload exceeds size limit (8 MB)."}), 413
        return "Payload Too Large", 413

    @flask_app.errorhandler(500)
    def server_error(e):
        logger.exception("Unhandled application error")
        if request.path.startswith("/api/"):
            return jsonify({"success": False, "message": "An internal server error occurred."}), 500
        return "<h3>500 Internal Server Error</h3>", 500

    return flask_app


app = create_app()


def init_app():
    """Ensure database tables and seed records exist when explicitly initialized."""
    try:
        from database.seed import seed_database

        seed_database()
    except Exception:
        logger.exception("Database initialization check failed")


if __name__ == "__main__":
    init_app()
    port = int(os.environ.get("PORT", 5000))
    debug_flag = bool(app.config.get("DEBUG", False))
    print(f"Starting KrishiLink Flask Server at http://127.0.0.1:{port} (env={Config.ENV}, debug={debug_flag})")
    app.run(host="0.0.0.0", port=port, debug=debug_flag, threaded=True)
