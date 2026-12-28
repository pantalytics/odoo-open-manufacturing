# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.addons.web.tests.test_js import WebSuite
from odoo.tests import tagged


@tagged("post_install", "-at_install")
class ShopFloorQualitySuite(WebSuite):
    """Only the JavaScript unit tests of this module."""

    def get_hoot_filters(self):
        self._test_params = [("+", "@pan_shop_floor_quality")]
        return super().get_hoot_filters()

    def test_pan_shop_floor_quality(self):
        self.test_unit_desktop()
