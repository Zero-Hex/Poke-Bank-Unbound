"""HTTP route blueprints (phase 7b of the monolith breakup).

Each module groups one feature area's routes; URLs are unchanged (no
url_prefix). The ORDERED before-request hook chain stays on the Flask app in
app.py and applies to every blueprint route exactly as before.
"""

def register_routes(app):
    from routes.static_routes import bp as static_routes_bp
    app.register_blueprint(static_routes_bp)
    from routes.save_routes import bp as save_routes_bp
    app.register_blueprint(save_routes_bp)
    from routes.dex_routes import bp as dex_routes_bp
    app.register_blueprint(dex_routes_bp)
    from routes.vault_routes import bp as vault_routes_bp
    app.register_blueprint(vault_routes_bp)
    from routes.trade_routes import bp as trade_routes_bp
    app.register_blueprint(trade_routes_bp)
    from routes.items_routes import bp as items_routes_bp
    app.register_blueprint(items_routes_bp)
    from routes.team_routes import bp as team_routes_bp
    app.register_blueprint(team_routes_bp)
    from routes.meta_routes import bp as meta_routes_bp
    app.register_blueprint(meta_routes_bp)
    from routes.builder_routes import bp as builder_routes_bp
    app.register_blueprint(builder_routes_bp)
