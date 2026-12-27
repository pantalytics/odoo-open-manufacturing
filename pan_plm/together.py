# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from collections import defaultdict

from odoo.exceptions import UserError
from odoo.modules.module import Manifest
from odoo.tools import parse_version


def _with_needs(needs, names):
    """These, what they need, what that needs, and so on."""
    found, new = set(), set(names)
    while new:
        found |= new
        new = set().union(*(needs.get(name, ()) for name in new)) - found
    return found


def together(cr, names):
    """What has to be updated with these modules. Odoo takes what needs them along, not what that needs in its turn: with a
    newer version of ours on the disk it runs into what is not in the database yet. Also when what is between them did not
    change."""
    cr.execute(
        """
        SELECT m.name, m.latest_version, d.name FROM ir_module_module m
        LEFT JOIN ir_module_module_dependency d ON d.module_id = m.id
        WHERE m.state IN ('installed', 'to upgrade')
        """
    )
    versions, needs = {}, defaultdict(set)
    for name, version, needed in cr.fetchall():
        versions[name] = version
        needs[name].add(needed)

    def is_behind(name):
        manifest = name.startswith("pan_") and Manifest.for_addon(name)
        return manifest and parse_version(versions[name] or "0") < parse_version(
            manifest["version"]
        )

    behind = {name for name in versions if is_behind(name)}
    result = set(names) & versions.keys()
    size = 0
    while size != len(result):
        size = len(result)
        result |= {name for name in versions if needs[name] & result}
        result |= behind & _with_needs(needs, result)
    return result


def refuse_apart(cr):
    """Before anything of a module is updated: half of ours would be new, and what comes at the end never done."""
    cr.execute("SELECT name FROM ir_module_module WHERE state = 'to upgrade'")
    names = {name for (name,) in cr.fetchall()}
    left_out = together(cr, names) - names
    if left_out:
        ours = sorted(name for name in names | left_out if name.startswith("pan_"))
        raise UserError(
            "These modules are updated together. Nothing of Engineering Changes was "
            f"changed. Start again with: -u {','.join(ours)}"
        )
