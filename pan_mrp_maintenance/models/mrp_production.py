# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models


class MrpProduction(models.Model):
    _inherit = "mrp.production"

    pan_maintenance_ids = fields.One2many(
        "maintenance.request", "pan_production_id", "Maintenance"
    )
    pan_maintenance_count = fields.Integer(
        "Maintenance Count", compute="_compute_pan_maintenance_count"
    )

    @api.depends("pan_maintenance_ids")
    def _compute_pan_maintenance_count(self):
        for production in self:
            production.pan_maintenance_count = len(production.pan_maintenance_ids)

    def action_pan_maintenance(self):
        """The requests made for this order."""
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id(
            "maintenance.hr_equipment_request_action"
        )
        return {
            **action,
            "domain": [("pan_production_id", "=", self.id)],
            "context": self._pan_maintenance_defaults(),
        }

    def action_pan_request_maintenance(self):
        self.ensure_one()
        return self.env["maintenance.request"]._pan_new(
            self._pan_maintenance_defaults()
        )

    def _pan_maintenance_defaults(self):
        """The work order somebody is at, else the first that is left."""
        orders = self.workorder_ids.filtered(
            lambda w: w.state not in ("done", "cancel")
        )
        orders = orders.filtered(lambda w: w.state == "progress") or orders
        return {
            "default_company_id": self.company_id.id,
            "default_pan_production_id": self.id,
            "default_pan_workorder_id": orders[:1].id,
            "default_pan_workcenter_id": orders[:1].workcenter_id.id,
        }
