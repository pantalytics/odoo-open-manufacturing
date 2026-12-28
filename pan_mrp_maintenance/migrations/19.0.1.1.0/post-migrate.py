# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).


def migrate(cr, version):
    """Until now a request blocked its work center from every open stage. It still does: who wants less, turns it off."""
    cr.execute("UPDATE maintenance_stage SET pan_confirmed = done IS NOT TRUE")
