# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.exceptions import UserError
from odoo.modules.module import Manifest
from odoo.tools import parse_version


def together(cr, names):
    """What has to be updated with these modules: what needs them, as Odoo does, and of ours also what that needs in its
    turn and is older in the database than on the disk."""
    cr.execute(
        """SELECT m.name, m.latest_version, array_remove(array_agg(d.name), NULL)
             FROM ir_module_module m LEFT JOIN ir_module_module_dependency d ON d.module_id = m.id
            WHERE m.state IN ('installed', 'to upgrade') GROUP BY m.id"""
    )
    needs, behind = {}, set()
    for name, version, needed in cr.fetchall():
        needs[name] = set(needed)
        manifest = name.startswith("pan_") and Manifest.for_addon(name)
        if manifest and parse_version(version or "0") < parse_version(
            manifest["version"]
        ):
            behind.add(name)
    found, new = set(), set(names) & needs.keys()
    while new:
        found |= new
        above = {name for name in needs if needs[name] & new}
        below = behind & set().union(*(needs[name] for name in new))
        new = (above | below) - found
    return found


def refuse_apart(cr):
    """Before anything of ours is updated: else it ends in an error of Odoo, with half of it done."""
    cr.execute("SELECT name FROM ir_module_module WHERE state = 'to upgrade'")
    names = {name for (name,) in cr.fetchall()}
    missing = together(cr, names) - names
    if missing:
        ours = sorted(name for name in names | missing if name.startswith("pan_"))
        raise UserError(
            "These modules are updated together. Nothing of Quality was changed. "
            f"Start again with: -u {','.join(ours)}"
        )
