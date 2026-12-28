# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import base64

from odoo import api, models
from odoo.addons.pan_shop_floor.models.shop_floor import Refused
from odoo.tools.mimetypes import guess_mimetype

PICTURES = ("image/jpeg", "image/png", "image/webp")


class PanShopFloor(models.AbstractModel):
    _inherit = "pan.shop.floor"

    @api.model
    def _payload(self, workorder, operator):
        # An order without work orders has no operation or step to say something about.
        bom = self._workorder_of(workorder).production_id.bom_id
        return {**super()._payload(workorder, operator), "can_suggest": bool(bom)}

    @api.model
    def _op_suggest(self, workorder, op, employee, age):
        """A better way to do this. Also when the work order is done by now: the idea is not."""
        what = op.get("what")
        name = str(op.get("title") or "").strip()[:200]
        note = str(op.get("note") or "").strip()[:5000]
        picture = op.get("picture") or None
        if not workorder.production_id.bom_id:
            raise Refused("gone", self.env._("There is no bill of materials."))
        values = {"kind": what, "note": note, "employee_id": employee.id}
        if what == "step":
            values["point"], name = self._suggested_step(workorder, op.get("step"))
        elif what == "text":
            name = name or note.split("\n")[0][:200]
        elif what != "new":
            raise Refused("unknown", self.env._("Unknown action."))
        if not name or (what == "step" and not note and not picture):
            raise Refused("title", self.env._("Say what has to change."))
        if picture:
            self._check_suggested_picture(picture)
            values["picture"] = picture
        self.env["pan.plm.change"]._suggest(workorder, {**values, "name": name})

    @api.model
    def _suggested_step(self, workorder, step):
        """The control point behind a step of this work order, and what it is called."""
        checks = getattr(self, "_checks", None)
        check = checks(workorder).filtered(lambda c: c.id == step) if checks else None
        if not check:
            raise Refused("gone", self.env._("This step is not there any more."))
        return check.point_id, check.title

    @api.model
    def _check_suggested_picture(self, picture):
        try:
            content = base64.b64decode(picture, validate=True)
        except (TypeError, ValueError):
            content = b""
        if guess_mimetype(content) not in PICTURES:
            raise Refused("picture", self.env._("This file is not a picture."))
