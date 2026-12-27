# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models

STEP = (
    "title",
    "sequence",
    "test_type",
    "measure_on",
    "product_ids",
    "product_category_ids",
    "note",
    "norm",
    "norm_unit",
    "tolerance_min",
    "tolerance_max",
    "must_pass",
    "failure_message",
    "failure_location_ids",
    "frequency",
    "frequency_percentage",
    "frequency_nth",
    "frequency_uom_id",
    "frequency_count",
    "frequency_unit",
    "sample_percentage",
)


def watched_steps(prefix):
    points = f"{prefix}.operation_ids.pan_point_ids"
    names = [f"{points}.{name}" for name in (*STEP, "active", "pan_origin_ref")]
    return [points, *names]


class PanQualityPoint(models.Model):
    _name = "pan.quality.point"
    _inherit = ["pan.quality.point", "pan.plm.part"]

    def _pan_bom(self):
        return self.operation_id.bom_id

    def write(self, vals):
        result = super().write(vals)
        if "operation_id" in vals:
            self.check_access("write")
        return result


class MrpProduction(models.Model):
    _inherit = "mrp.production"

    def _pan_why_not_moved(self):
        reason = super()._pan_why_not_moved()
        if not reason and self.sudo().pan_check_ids.filtered(
            lambda c: c.state != "none"
        ):
            return self.env._("Checks done")
        return reason

    def _pan_move_to(self, bom):
        """The open checks of the steps of the old version go with it, those of the new one come."""
        steps = self.sudo().pan_check_ids.filtered("point_id.operation_id")
        super()._pan_move_to(bom)
        steps.exists().filtered(
            lambda c: c.point_id.operation_id not in bom.operation_ids
        ).unlink()
        if self.state != "draft":
            self._pan_sync_checks()


class PanPlmSnapshot(models.AbstractModel):
    _inherit = "pan.plm.snapshot"

    @api.model
    def _take(self, bom, known=()):
        result = super()._take(bom, known)
        if result:
            before = (known or {}).get("step", {})
            bom = bom.with_context(active_test=False, lang=None)
            points = self._records(bom, "operation_ids").pan_point_ids
            result["step"] = {
                self._key(point, before): self._one(point, STEP, {})
                for point in points.filtered("active")
            }
        return result

    @api.model
    def _label(self, kind, one):
        if kind == "step":
            return one["values"]["title"][1]
        return super()._label(kind, one)


class PanPlmChange(models.Model):
    _inherit = "pan.plm.change"

    @api.depends(*watched_steps("bom_id"), *watched_steps("new_bom_id"))
    def _compute_difference(self):
        return super()._compute_difference()

    @api.model
    def _part_fields(self):
        return {**super()._part_fields(), "step": "operation_ids"}

    def _parts(self, bom, kind):
        parts = super()._parts(bom, kind)
        return parts.pan_point_ids if kind == "step" else parts

    def _match_parts(self, current, documents, known):
        result = super()._match_parts(current, documents, known)
        self._match(
            current.operation_ids.pan_point_ids,
            self.new_bom_id.operation_ids.pan_point_ids,
            known.get("step", {}),
        )
        return result


class PanPlmChangeLine(models.Model):
    _inherit = "pan.plm.change.line"

    kind = fields.Selection(
        selection_add=[("step", "Quality Step")], ondelete={"step": "cascade"}
    )

    @api.model
    def _models(self):
        return {**super()._models(), "step": "pan.quality.point"}
