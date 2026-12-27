# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models


class PanQualityPoint(models.Model):
    _inherit = "pan.quality.point"

    operation_id = fields.Many2one(
        "mrp.routing.workcenter",
        "Work Order Operation",
        index="btree_not_null",
        ondelete="set null",
        check_company=True,
        help="The check is a step of this operation, and has to be done before the work order is.",
    )
    workcenter_id = fields.Many2one(related="operation_id.workcenter_id")

    @api.constrains("operation_id")
    def _check_operation(self):
        self._check_operations()

    def _has_operations(self):
        return super()._has_operations() or bool(self.operation_id)

    @api.model
    def _for_operation(self, picking_type, company, on_demand=False):
        """The points of an operation belong to its work orders only."""
        points = super()._for_operation(picking_type, company, on_demand)
        return points.filtered(lambda p: not p.operation_id)


class PanQualityCheck(models.Model):
    _inherit = "pan.quality.check"

    production_id = fields.Many2one(
        "mrp.production",
        "Manufacturing Order",
        index="btree_not_null",
        ondelete="cascade",
        check_company=True,
    )
    workorder_id = fields.Many2one(
        "mrp.workorder",
        "Work Order",
        index="btree_not_null",
        ondelete="set null",
        check_company=True,
    )
    workcenter_id = fields.Many2one(
        "mrp.workcenter",
        "Work Center",
        compute="_compute_workcenter_id",
        store=True,
        index="btree_not_null",
    )

    @api.depends("workorder_id.workcenter_id")
    def _compute_workcenter_id(self):
        for check in self:
            check.workcenter_id = check.workorder_id.workcenter_id

    @api.model
    def _protected_fields(self):
        return super()._protected_fields() | {"production_id", "workorder_id"}

    @api.depends("production_id.qty_producing", "production_id.product_qty")
    def _compute_sample(self):
        return super()._compute_sample()

    def _quantity(self):
        production = self.production_id
        if not production or self.product_id != production.product_id:
            return super()._quantity()
        if self.lot_name and production.product_tracking == "serial":
            return 1, production.product_uom_id
        quantity = production.qty_producing or production.product_qty
        return quantity, production.product_uom_id

    def _document(self):
        return self.production_id or super()._document()

    def _processed_with(self, document):
        """A subcontracted order is closed by who receives it, and that is somebody of the warehouse."""
        if document == self.production_id:
            order = document.sudo()
            if order.bom_id.type == "subcontract":
                receipt = order.move_finished_ids.move_dest_ids.picking_id
                return receipt.sudo(self.env.su) or document
        return super()._processed_with(document)

    def _document_lines(self):
        moves = self.production_id.move_finished_ids
        if self.production_id.bom_id.type == "subcontract":
            # What a subcontractor made comes in with the receipt, and that is where it can go elsewhere.
            moves = moves.move_dest_ids
        return moves.move_line_ids if moves else super()._document_lines()

    def _lines(self):
        """A product without lots has no lines before the order is done, so its check cannot be about one."""
        if (
            self.production_id
            and not self.lot_name
            and self.point_id.measure_on == "line"
        ):
            return (
                self.sudo()
                ._document_lines()
                .filtered(lambda line: line.product_id == self.product_id)
            )
        return super()._lines()

    def _failed_product(self):
        return (
            self.product_id
            or self.production_id.product_id
            or super()._failed_product()
        )

    def _failed_from(self):
        order = self.production_id
        product = order.product_id
        if not order or self._failed_product() != product:
            return super()._failed_from()
        if product.tracking == "serial":
            names = order.lot_producing_ids.mapped("name") or [False]
            there = dict.fromkeys(names, 1)
        else:
            quantity, unit = order.qty_producing or order.product_qty, product.uom_id
            quantity = order.product_uom_id._compute_quantity(quantity, unit)
            there = {order.lot_producing_ids[:1].name or False: quantity}
        if self.lot_name:
            there = {n: q for n, q in there.items() if n == self.lot_name}
        return there

    def _label_rows(self):
        """What the order makes, also before it is in stock."""
        order = self.production_id
        product = order.product_id
        if not order or self.product_id not in (product, product.browse()):
            return super()._label_rows()
        quantity = order.product_uom_id._compute_quantity(
            order.qty_producing or order.product_qty, product.uom_id
        )
        if product.tracking == "none":
            return [(product, self.env["stock.lot"], False, quantity)]
        lots = order.lot_producing_ids
        if self.lot_name:
            lots = lots.filtered(lambda lot: lot.name == self.lot_name)
        if product.tracking == "serial" or len(lots) > 1:
            quantity = 1
        return [(product, lot, lot.name, quantity) for lot in lots] or [
            (product, lots, False, quantity)
        ]

    def _alert_values(self):
        return {
            **super()._alert_values(),
            "production_id": self.production_id.id,
            "workorder_id": self.workorder_id.id,
            "workcenter_id": self.workcenter_id.id,
        }


class PanQualityAlert(models.Model):
    _inherit = "pan.quality.alert"

    production_id = fields.Many2one(
        "mrp.production",
        "Manufacturing Order",
        index="btree_not_null",
        check_company=True,
    )
    workorder_id = fields.Many2one(
        "mrp.workorder", "Work Order", index="btree_not_null", check_company=True
    )
    workcenter_id = fields.Many2one("mrp.workcenter", "Work Center", check_company=True)
