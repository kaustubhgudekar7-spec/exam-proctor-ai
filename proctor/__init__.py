"""Exam Proctor AI: local, human-review-first exam monitoring."""
import logging

from flask import Flask

from config import Config

__version__ = "1.0.0"


def create_app(overrides=None, detector=None):
    """Application factory. `detector` can be injected (used by tests)."""
    from . import database
    from .routes import bp
    from .session_service import SessionService

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app = Flask(__name__, template_folder="../templates", static_folder="../static")
    app.config.from_object(Config)
    app.config.update(overrides or {})
    database.init_db(app.config["DATABASE"])

    if detector is None:
        from .detector import Detector
        detector = Detector(app.config)
    service = SessionService(app.config, detector)
    service.close_interrupted()
    app.extensions["proctor"] = service
    app.register_blueprint(bp)
    return app
