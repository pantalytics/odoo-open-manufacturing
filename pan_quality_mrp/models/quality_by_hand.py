# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models
from odoo.exceptions import UserError


class MrpProduction(models.Model):
    _inherit = "mrp.production"

    def _pan_by_hand_products(self):
        moves = self.move_finished_ids.filtered(lambda m: m.state != "cancel")
        return self.product_id | moves.product_id

    def _pan_lot_names(self, product):
        lots = self.lot_producing_ids.filtered(lambda lot: lot.product_id == product)
        return set(lots.mapped("name"))


class MrpWorkorder(models.Model):
    """A check of a work order is one of its manufacturing order, that has to be done before the work order is."""

    _inherit = "mrp.workorder"

    def action_pan_create_check(self):
        self.ensure_one()
        self._pan_check_by_hand()
        order = self.production_id
        return order.action_pan_create_check(
            workorder_id=self.id, product_id=order.product_id.id
        )

    def _pan_check_by_hand(self):
        if self.state in ("done", "cancel"):
            raise UserError(self.env._("%s is closed already.", self.display_name))

    def _pan_by_hand_products(self):
        return self.production_id.product_id

    def _pan_lot_names(self, product):
        return self.production_id._pan_lot_names(product)

    def _pan_by_hand_fields(self):
        return self.production_id._pan_by_hand_fields()

    def _pan_on_demand(self, product=None):
        return self.production_id._pan_on_demand(product, {"workorder_id": self.id})

    def _pan_make_check(self, values, product=None, lot_name=False):
        self.ensure_one()
        self._pan_check_by_hand()
        return self.production_id._pan_make_check(
            values, product, lot_name, {"workorder_id": self.id}
        )
