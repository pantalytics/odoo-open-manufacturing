# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from importlib import import_module


def refuse_apart(cr):
    """Quality and Engineering Changes are updated as a whole, and some of their modules need Shop Floor: whichever is
    installed says what has to come along, before anything of Shop Floor is updated."""
    cr.execute(
        """SELECT name FROM ir_module_module
            WHERE name IN ('pan_plm', 'pan_quality') AND state IN ('installed', 'to upgrade')"""
    )
    for (name,) in cr.fetchall():
        import_module(f"odoo.addons.{name}.together").refuse_apart(cr)
