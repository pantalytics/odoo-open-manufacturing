# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields, models


class MrpRoutingWorkcenter(models.Model):
    _inherit = "mrp.routing.workcenter"

    pan_point_ids = fields.One2many(
        "pan.quality.point",
        "operation_id",
        "Quality Steps",
        copy=True,
        help="The checks and instructions of this operation, in this order.",
    )
    pan_point_count = fields.Integer(
        "Quality Steps Count", compute="_compute_pan_point_count"
    )

    def _compute_pan_point_count(self):
        counts = dict(
            self.env["pan.quality.point"]._read_group(
                [("operation_id", "in", self.ids)], ["operation_id"], ["__count"]
            )
        )
        for operation in self:
            operation.pan_point_count = counts.get(operation, 0)

    def unlink(self):
        """A point that was used stays, archived: the results of its checks refer to it."""
        points = (
            self.env["pan.quality.point"]
            .sudo()
            .with_context(active_test=False)
            .search([("operation_id", "in", self.ids)])
        )
        used = points.filtered("check_count")
        used.filtered("active").active = False
        # The rest goes with the operation, whoever may delete that.
        (points - used).unlink()
        return super().unlink()

    def action_pan_points(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id(
            "pan_quality.action_point"
        )
        product = self.bom_id.product_id
        return dict(
            action,
            name=self.name,
            domain=[("operation_id", "=", self.id)],
            context={
                "default_operation_id": self.id,
                "default_measure_on": "product",
                "default_product_ids": product.ids,
                "default_company_id": self.company_id.id or self.env.company.id,
            },
        )
