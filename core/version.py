"""Single source of truth for the app version (moved from app.py in phase 6 so
service modules can stamp reports without importing the Flask app)."""

VERSION = "3.0.0"
GITHUB_RELEASES_API = "https://api.github.com/repos/Zero-Hex/Poke-Bank-Unbound/releases/latest"
