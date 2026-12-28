# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from markupsafe import Markup

from odoo import api, fields, models
from odoo.tools import plaintext2html


class PanPlmSuggestion(models.Model):
    """What somebody on the shop floor wants to be different, in their own words. Only the shop floor writes them."""

    _name = "pan.plm.suggestion"
    _description = "Suggestion from the Shop Floor"
    _order = "id"

    change_id = fields.Many2one(
        "pan.plm.change", required=True, readonly=True, index=True, ondelete="cascade"
    )
    kind = fields.Selection(
        [("step", "Change a Step"), ("new", "New Step"), ("text", "Other")],
        "What",
        required=True,
        readonly=True,
    )
    name = fields.Char("Suggestion", required=True, readonly=True)
    note = fields.Text(readonly=True)
    picture = fields.Image(
        max_width=1920, max_height=1920, attachment=True, readonly=True
    )
    # As it was called then: an operation can be taken out of a later version.
    operation = fields.Char(readonly=True)
    workorder_id = fields.Many2one(
        "mrp.workorder", "Work Order", readonly=True, ondelete="set null"
    )
    production_id = fields.Many2one(related="workorder_id.production_id")
    user_id = fields.Many2one("res.users", "User", readonly=True, ondelete="set null")
    employee_id = fields.Many2one(
        "hr.employee", "Employee", readonly=True, ondelete="set null"
    )
    by = fields.Char("Suggested By", compute="_compute_by", compute_sudo=True)

    @api.depends("user_id", "employee_id")
    def _compute_by(self):
        for suggestion in self:
            suggestion.by = suggestion.employee_id.name or suggestion.user_id.name


class PanPlmChange(models.Model):
    _inherit = "pan.plm.change"

    suggestion_ids = fields.One2many(
        "pan.plm.suggestion", "change_id", "Suggestions", readonly=True, copy=False
    )

    @api.model
    def _protected_fields(self):
        return super()._protected_fields() | {"suggestion_ids"}

    @api.model
    def _suggest(self, workorder, values):
        """A suggestion about a work order, on the change that collects them for its bill of materials. Whoever stands
        there has no rights here: all of it was checked before, and is done by the server."""
        bom = workorder.production_id.bom_id.sudo()._pan_now()
        # Two operators at once make one change: the second is run again, and finds it.
        bom.flush_recordset()
        self.env.cr.execute(
            "UPDATE mrp_bom SET write_date = write_date WHERE id = %s", [bom.id]
        )
        change = self._collecting(bom, workorder.company_id)
        if not change:
            change = self.sudo().create(
                {
                    "name": f"{workorder.name}: {values['name']}",
                    "company_id": workorder.company_id.id,
                    "product_tmpl_id": bom.product_tmpl_id.id,
                    "bom_id": bom.id,
                    "production_id": workorder.production_id.id,
                    # Not of who thought of it: the engineers divide the work.
                    "user_id": False,
                }
            )
        suggestion = change.suggestion_ids.create(
            {
                "change_id": change.id,
                "operation": workorder.name,
                "workorder_id": workorder.id,
                "user_id": self.env.uid,
                **{key: value for key, value in values.items() if key != "point"},
            }
        )
        change._suggest_step(suggestion, workorder.operation_id, values.get("point"))
        text = " · ".join(filter(None, (suggestion.name, suggestion.note)))
        change.message_post(body=f"{suggestion.by}: {text}")
        return suggestion

    @api.model
    def _collecting(self, bom, company):
        """Until somebody moves it on: from then on it is theirs, and approved as it is."""
        open_ones = self.sudo().search(
            [
                ("bom_id", "=", bom.id),
                ("company_id", "=", company.id),
                ("state", "in", ("draft", "progress")),
                ("suggestion_ids", "!=", False),
            ],
            order="id",
        )
        return open_ones.filtered(lambda c: c.stage_id == c._stages()[:1])[:1]

    # -- with Quality ---------------------------------------------------------------------------

    def _suggest_step(self, suggestion, operation, point):
        """With Quality a step is a control point: it is in the new version at once, for an engineer to finish. Without,
        or when that operation is gone, the words on the change are all there is."""
        if (
            suggestion.kind == "text"
            or "pan_point_ids" not in operation._fields
            or not self.bom_id.active
        ):
            return
        if self.state == "draft":
            self.action_start()
        operation = self._same(self.new_bom_id.operation_ids, operation)
        if not operation:
            return
        points = operation.pan_point_ids
        if suggestion.kind == "new":
            step = points.create(
                {
                    "title": suggestion.name,
                    "operation_id": operation.id,
                    "company_id": self.company_id.id,
                    "test_type": "instructions",
                    "measure_on": "product",
                    "product_ids": [(6, 0, self.new_bom_id.product_id.ids)],
                    "sequence": max(points.mapped("sequence"), default=0) + 1,
                }
            )
        else:
            step = self._same(points, point)
        if step:
            step.note = (step.note or Markup("")) + self._instruction(suggestion, step)

    @api.model
    def _same(self, parts, part):
        """The part of the new version that comes from this one, over any number of versions."""
        key = self.env["pan.plm.snapshot"]._key
        known = {str(part.id): True}
        return parts.filtered(lambda p: key(p, known) == str(part.id))[:1]

    @api.model
    def _instruction(self, suggestion, step):
        text = plaintext2html(suggestion.note) if suggestion.note else Markup("")
        if suggestion.picture:
            # Of the step itself: who may read the step sees it, and a copy keeps it.
            picture = self.env["ir.attachment"].create(
                {
                    "name": suggestion.name,
                    "datas": suggestion.picture,
                    "res_model": step._name,
                    "res_id": step.id,
                }
            )
            text += Markup('<p><img src="/web/image/%s" class="img-fluid"/></p>') % (
                picture.id
            )
        return text
