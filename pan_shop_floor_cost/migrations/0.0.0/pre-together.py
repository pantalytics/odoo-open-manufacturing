# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.addons.pan_shop_floor.together import refuse_apart


def migrate(cr, version):
    refuse_apart(cr)
