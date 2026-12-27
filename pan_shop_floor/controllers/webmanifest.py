# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.addons.web.controllers.webmanifest import WebManifest


class ShopFloorManifest(WebManifest):
    def _get_scoped_app_icons(self, app_id):
        """Odoo looks for an svg only, and gives an app without one its own icon."""
        if app_id != "pan_shop_floor":
            return super()._get_scoped_app_icons(app_id)
        src = "/pan_shop_floor/static/description/icon.png"
        return [{"src": src, "sizes": "512x512", "type": "image/png"}]
