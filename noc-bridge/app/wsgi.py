"""Точка входа для gunicorn: app.wsgi:application"""

from .main import app as application
from .main import start_background

__all__ = ["application"]

start_background()
