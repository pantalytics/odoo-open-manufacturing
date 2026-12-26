# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models


class MrpProduction(models.Model):
    _inherit = "mrp.production"

    def copy(self, default=None):
        """A backorder is the rest of the same work and keeps its people; a duplicate is new work."""
        copies = super().copy(default)
        copies.workorder_ids.pan_assigned_employee_ids = False
        return copies

    def _split_productions(self, *args, **kwargs):
        """What failed at a later work order has to be made again from the first one on. Odoo only looks at what came out
        of each, and would leave the work order out."""
        asked = {production: production.product_qty for production in self}
        productions = super()._split_productions(*args, **kwargs)
        for production in self:
            works = production.workorder_ids.sorted("id")
            rest = (productions - self).filtered(
                lambda p, old=production: (
                    p.production_group_id == old.production_group_id
                )
            )
            if len(rest) != 1 or not any(works.mapped("pan_qty_failed")):
                continue
            order = production.workorder_ids
            for old, new in zip(works, rest.workorder_ids.sorted("id"), strict=False):
                failed = sum(
                    order[order.ids.index(old.id) + 1 :].mapped("pan_qty_failed")
                )
                todo = max(asked[production] - old._pan_qty_out() + failed, 0)
                there = max(rest.product_qty - todo, 0)
                if there != new.qty_reported_from_previous_wo:
                    new.qty_reported_from_previous_wo = there
                    if new.state == "cancel":
                        new.state = "ready"
            rest.workorder_ids._compute_state()
        return productions
