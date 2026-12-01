import os
import threading
import time as _time
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for
from flask_login import current_user
from werkzeug.middleware.proxy_fix import ProxyFix
from config import Config
from .extensions import db, migrate, login_manager, csrf


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    if not app.config.get("TESTING") and app.config["SECRET_KEY"] == "dev-only-change-me":
        app.logger.warning("SECRET_KEY is not set - using an insecure development key. Set it in .env.")

    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    csrf.init_app(app)
    from . import models  # noqa: F401  (register tables for migrations)

    @login_manager.user_loader
    def load_user(uid):
        return db.session.get(models.User, int(uid))

    from .routes import register_blueprints
    register_blueprints(app)

    from .utils import money
    from .services import settings as cfg
    from .models import STATUS_LABELS

    @app.context_processor
    def inject():
        return dict(money=money, company_name=cfg.get("company_name"), STATUS_LABELS=STATUS_LABELS,
                    now=datetime.now(), cur=cfg.get("currency_symbol"))

    @app.template_filter("hm")
    def hm(minutes):
        minutes = int(minutes or 0)
        return f"{minutes // 60}h {minutes % 60:02d}m" if minutes else "-"

    @app.template_filter("t")
    def tfmt(dt):
        return dt.strftime("%I:%M %p").lstrip("0") if dt else "-"

    @app.after_request
    def headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        if request.endpoint and request.endpoint != "static":
            resp.headers.setdefault("Cache-Control", "no-store")  # never cache pages with salary data
        return resp

    @app.errorhandler(403)
    def e403(e):
        return render_template("error.html", code=403, title="Access denied",
                               message="Your role does not have permission to open this page."), 403

    @app.errorhandler(404)
    def e404(e):
        return render_template("error.html", code=404, title="Page not found",
                               message="The page or record you asked for does not exist."), 404

    @app.errorhandler(500)
    def e500(e):
        db.session.rollback()
        return render_template("error.html", code=500, title="Something went wrong",
                               message="The error has been logged. Try again, or contact your administrator."), 500

    from .cli import register_cli
    register_cli(app)
    if app.config.get("ENABLE_SCHEDULER") and not app.config.get("TESTING"):
        start_scheduler(app)
    return app


def start_scheduler(app):
    """Minimal in-process scheduler: syncs pull-capable devices whose interval has elapsed. Use ONE worker."""
    def loop():
        from .models import BiometricDevice
        from .services import biometric_sync, attendance_engine
        while True:
            _time.sleep(60)
            with app.app_context():
                try:
                    for dev in BiometricDevice.query.filter_by(is_active=True).all():
                        due = dev.last_sync_at is None or (datetime.now() - dev.last_sync_at).total_seconds() >= dev.sync_interval_minutes * 60
                        if due and dev.connection_type in ("mock",):
                            _, emps, dates = biometric_sync.run_sync(dev)
                            if dates:
                                attendance_engine.process_range(min(dates), max(dates), employee_ids=emps)
                                db.session.commit()
                except Exception as exc:
                    app.logger.error("Scheduler error: %s", exc)
                    db.session.rollback()
    threading.Thread(target=loop, daemon=True, name="biopay-sync").start()
