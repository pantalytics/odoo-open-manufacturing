# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models

STEP = (
    "title",
    "sequence",
    "test_type",
    "test_report_type",
    "measure_on",
    "product_ids",
    "product_category_ids",
    "note",
    "worksheet_document",
    "worksheet_document_page",
    "questions",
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
    "picking_type_ids",
    "team_id",
    "user_id",
    "reason",
    "operation_id",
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

    def _questions_changed(self):
        super()._questions_changed()
        self.sudo()._pan_bom()._pan_ask_again()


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
            keys = self._keys(points.filtered("active"), before)
            operations = self._keys(
                self._records(bom, "operation_ids"),
                (known or {}).get("operation", {}),
            )
            result["step"] = {
                key: self._one(point, STEP, operations) for point, key in keys.items()
            }
        return result

    def _value(self, record, name, keys):
        """Of a file: which one it is, not what is in it."""
        if name == "worksheet_document":
            key = record._worksheet_key()
            return [key, key and (record.worksheet_document_name or "PDF") or ""]
        if name == "questions":
            lines = [
                " ".join(filter(None, [one["name"], self._limits(one)]))
                for one in record.questions or []
            ]
            return [record.questions or False, ", ".join(lines)]
        return super()._value(record, name, keys)

    def _limits(self, question):
        limits = self.env["pan.quality.check"]._question_limits(question)
        return limits and f"({limits})"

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
        # Those of an archived operation are in no version.
        return parts.filtered("active").pan_point_ids if kind == "step" else parts

    def _bring_up_to_date(self, theirs=()):
        """What a step asks belongs to its type: a Worksheet without questions is none."""
        types = {(kind, key) for kind, key, name in theirs if name == "test_type"}
        more = {
            (row["kind"], key, "questions")
            for key, row, _mine in (self.sudo()._undone() if types else ())
            if row["field_name"] == "questions" and (row["kind"], key) in types
        }
        return super()._bring_up_to_date({*theirs, *more})

    def _values_of(self, there, names):
        """A worksheet comes with its name, questions with their template."""
        if there._name != "pan.quality.point":
            return super()._values_of(there, names)
        names = ["template_id" if name == "questions" else name for name in names]
        if "worksheet_document" in names:
            names.append("worksheet_document_name")
        return super()._values_of(there, names)

    def _has_no_place(self, there, name):
        """A step without its operation would be a control point for every order."""
        if there._name == "pan.quality.point" and name == "operation_id":
            return not self._mapped(there, name)
        return super()._has_no_place(there, name)

    def _copy_part(self, there):
        """With an operation that was taken over its steps came along. Not one that is here already, in another operation:
        whether that one moves is a choice of its own."""
        if there._name == "mrp.routing.workcenter":
            here = self.new_bom_id.operation_ids.pan_point_ids.mapped("pan_origin_ref")
            copy = super()._copy_part(there)
            copy.pan_point_ids.filtered(lambda p: p.pan_origin_ref in here).unlink()
            return copy
        if there._name != "pan.quality.point":
            return super()._copy_part(there)
        operation = self._mapped(there, "operation_id")
        came = operation.pan_point_ids.filtered(lambda p: p.pan_origin_ref == there.id)
        return came[:1] or (super()._copy_part(there) if operation else None)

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
