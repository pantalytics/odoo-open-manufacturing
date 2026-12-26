# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, models


class PanShopFloor(models.AbstractModel):
    _inherit = "pan.shop.floor"

    @api.model
    def workorder(self, workorder_id, operator=None):
        """One work order with everything on its screen."""
        self._check_user()
        workorder = self._readable("mrp.workorder", workorder_id)
        if not workorder:
            return {"id": workorder_id, "gone": True}
        return self._payload(workorder, self._employee(operator, strict=False))

    @api.model
    def _payload(self, workorder, employee):
        production = workorder.production_id
        siblings = production.workorder_ids.filtered(lambda w: w.state != "cancel")
        place = siblings.ids.index(workorder.id) + 1 if workorder in siblings else 0
        running = self._running(workorder)
        product = production.product_id
        waiting = workorder.blocked_by_workorder_ids.filtered(
            lambda w: w.state not in ("done", "cancel")
        )
        return {
            **self._card(workorder),
            **self._who(employee),
            "workcenter": self._center(workorder.workcenter_id, employee),
            "production_state": production.state,
            "place": self.env._(
                "%(place)s of %(total)s", place=place, total=len(siblings)
            )
            if len(siblings) > 1
            else "",
            "is_last": workorder == siblings[-1:],
            "waits_for": ", ".join(waiting.mapped("name"))
            if workorder.state == "blocked"
            else "",
            "image": f"/web/image/product.product/{product.id}/image_256"
            if product.image_128
            else False,
            "minutes": workorder.get_duration(),
            "expected": workorder.duration_expected,
            "mine": any(self._is_own(entry, employee) for entry in running),
            "tracking": production.product_tracking,
            "lots": production.lot_producing_ids.mapped("name"),
            "steps": self._steps(workorder),
            "has_alerts": False,
            "components": [
                self._component(move) for move in self._components(workorder)
            ],
            "digits": self.env["decimal.precision"].precision_get("Product Unit"),
        }

    @api.model
    def _is_own(self, entry, employee):
        """Whether this open time is of who stands here."""
        return entry["user"] == self.env.uid and (
            not self.env.company.pan_shop_floor_sign_in
            or entry["employee"] == employee.id
        )

    @api.model
    def _components(self, workorder):
        return workorder.move_raw_ids.filtered(
            lambda m: m.state != "cancel" and not m.scrap_id
        )

    @api.model
    def _used(self, move):
        """What is, or by default will be, consumed."""
        if move.state == "done":
            return move.quantity
        if move.has_tracking != "none" or move.picked:
            return sum(
                line.product_uom_id._compute_quantity(line.quantity, move.product_uom)
                for line in move.move_line_ids
                if line.picked
            )
        return self._needed(move)

    @api.model
    def _needed(self, move):
        """For what is made now, not for the whole order."""
        production = move.raw_material_production_id
        qty = production.qty_producing or production.product_qty
        return move.product_uom.round(
            (qty - production.qty_produced) * move.unit_factor
        )

    @api.model
    def _component(self, move):
        lines = move.move_line_ids.filtered("lot_id")
        return {
            "id": move.id,
            "product_id": move.product_id.id,
            "product": move.product_id.display_name,
            "barcode": move.product_id.barcode or "",
            "unit": move.product_uom.name,
            "needed": self._needed(move),
            "used": self._used(move),
            "picked": move.picked,
            "tracking": move.has_tracking,
            "done": move.state == "done",
            "lots": [
                {
                    "name": line.lot_id.name,
                    "qty": line.product_uom_id._compute_quantity(
                        line.quantity, move.product_uom
                    ),
                    "picked": line.picked,
                }
                for line in lines
            ],
        }

    @api.model
    def reasons(self):
        """Why a work center stops."""
        self._check_user()
        losses = self.env["mrp.workcenter.productivity.loss"].search(
            [("loss_type", "in", ("availability", "quality")), ("manual", "=", True)]
        )
        return [{"id": loss.id, "name": loss.name} for loss in losses]
