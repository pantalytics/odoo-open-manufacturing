# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import base64

from odoo import api, models
from odoo.addons.pan_shop_floor.models.shop_floor import Refused
from odoo.tools.mimetypes import guess_mimetype

PICTURES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}


class PanShopFloor(models.AbstractModel):
    _inherit = "pan.shop.floor"

    @api.model
    def _payload(self, workorder, operator):
        payload = super()._payload(workorder, operator)
        equipment = self._equipment(workorder)
        payload["maintenance"] = {
            "equipment": [{"id": e.id, "name": e.display_name} for e in equipment]
        }
        return payload

    @api.model
    def _equipment(self, work):
        """What stands at the work center. An order without work orders is at none."""
        if work._name != "mrp.workorder":
            return self.env["maintenance.equipment"]
        return self.env["maintenance.equipment"].search(
            [
                ("pan_workcenter_id", "=", work.workcenter_id.id),
                ("company_id", "in", [False, work.company_id.id]),
            ]
        )

    @api.model
    def _op_maintenance(self, workorder, op, employee, age):
        """Something here needs repair. Also when the work order is done by now: the machine is not."""
        title = str(op.get("title") or "").strip()[:200]
        if not title:
            raise Refused("title", self.env._("Say what is wrong."))
        chosen = op.get("equipment")
        equipment = self._equipment(workorder).filtered(lambda e: e.id == chosen)
        if chosen and not equipment:
            raise Refused(
                "equipment", self.env._("This equipment is not at the work center.")
            )
        company = workorder.company_id
        team = equipment.maintenance_team_id or self.env["maintenance.team"].search(
            [("company_id", "in", [False, company.id])], order="company_id", limit=1
        )
        if not team:
            raise Refused("team", self.env._("There is no maintenance team."))
        picture = op.get("picture")
        content, kind = self._maintenance_picture(picture) if picture else (None, None)
        Request = self.env["maintenance.request"].with_company(company)
        values = {
            "name": title,
            "company_id": company.id,
            "maintenance_team_id": team.id,
            "equipment_id": equipment.id,
            "maintenance_type": "corrective",
        }
        if workorder._name == "mrp.workorder":
            values["pan_workorder_id"] = workorder.id
            values["pan_workcenter_id"] = workorder.workcenter_id.id
        else:
            values["pan_production_id"] = workorder.id
        if employee and "employee_id" in Request._fields:
            values["employee_id"] = employee.id
        request = Request.create(values)
        if content:
            request.message_post(attachments=[(f"picture.{kind}", content)])

    @api.model
    def _maintenance_picture(self, picture):
        try:
            content = base64.b64decode(picture, validate=True)
        except (TypeError, ValueError):
            content = b""
        kind = PICTURES.get(guess_mimetype(content))
        if not kind:
            raise Refused("picture", self.env._("This file is not a picture."))
        return content, kind
