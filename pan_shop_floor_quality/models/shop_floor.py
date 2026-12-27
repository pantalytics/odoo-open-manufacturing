# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.addons.pan_quality.models.quality_check_answer import OutsideLimits
from odoo.addons.pan_shop_floor.models.shop_floor import Ask, Refused
from odoo.exceptions import UserError


class PanShopFloor(models.AbstractModel):
    """The steps of a work order are its quality checks."""

    _inherit = "pan.shop.floor"

    @api.model
    def _checks(self, workorder):
        """The checks of a work order. Those of the order as a whole are at its last one, or on the order itself."""
        production = self._order_of(workorder)
        checks = production.sudo().pan_check_ids
        own = checks.filtered(lambda c: c.workorder_id == self._workorder_of(workorder))
        siblings = self._active(production)
        if self._workorder_of(workorder) == siblings[-1:]:
            own |= checks.filtered(lambda c: c.workorder_id not in siblings)
        return own.filtered(lambda c: not c.replaced_by_id).sorted(
            lambda c: (c.point_id.sequence, c.id)
        )

    @api.model
    def _payload(self, workorder, operator):
        self._order_of(workorder)._pan_sync_checks()
        return {**super()._payload(workorder, operator), "has_alerts": True}

    @api.model
    def _steps_todo(self, workorder):
        return super()._steps_todo(workorder) + len(
            self._checks(workorder).filtered("is_blocking")
        )

    @api.model
    def _steps(self, workorder):
        return super()._steps(workorder) + [
            self._step(check) for check in self._checks(workorder)
        ]

    @api.model
    def _step(self, check):
        locations = check.point_id.failure_location_ids
        return {
            "id": check.id,
            "title": check.title,
            "type": check.test_type,
            "state": check.state,
            "blocks": check.is_blocking,
            "note": check.note or "",
            "worksheet": check._worksheet(),
            "questions": check._worksheet_rows()
            if check.test_type == "worksheet"
            else [],
            "limits": check._limits_text() or "",
            "judged": check.test_type == "measure" and not check.has_limits,
            "unit": check.norm_unit or "",
            "sample": check.sample or "",
            "lot": check.lot_name or "",
            "measure": check.measure if check.has_measure else None,
            "picture": f"/web/image/pan.quality.check/{check.id}/picture"
            if check.picture
            else "",
            "remark": check.additional_note or "",
            "by": check._answered_by(),
            "at": fields.Datetime.to_string(check.control_date)
            if check.control_date
            else "",
            "failure_message": (check.state == "fail" and check.failure_message) or "",
            "accepted": check.accepted_by_id.name or "",
            "location": ": ".join(
                filter(
                    None, [check.failure_location_id.display_name, check.failed_text]
                )
            ),
            "failed_from": self._step_failed_from(check),
            "locations": [
                {"id": location.id, "name": location.display_name}
                for location in locations
            ]
            if check.state == "fail"
            else [],
        }

    @api.model
    def _step_failed_from(self, check):
        """How many can fail, in the unit of the product, and which serial numbers when they are known."""
        product = check._failed_product()
        there = check._failed_from() if check.state == "fail" else {}
        serial = product.tracking == "serial" and False not in there
        return {
            "total": sum(there.values()),
            "unit": product.uom_id.name or "",
            "digits": self.env["decimal.precision"].precision_get("Product Unit"),
            "lots": list(there) if serial else [],
        }

    @api.model
    def label(self, step):
        """The label of a step, for the screen to print. The step is passed with a tap after that."""
        self._check_user()
        check = self._readable("pan.quality.check", step)
        if not check:
            raise UserError(self.env._("This step is not there any more."))
        return check.action_print_label()

    # -- taps ----------------------------------------------------------------------------------

    @api.model
    def _order_kinds(self):
        return super()._order_kinds() | {"step", "again", "location", "alert"}

    @api.model
    def _check_of(self, workorder, op):
        """The check of a tap, as it is now: somebody else may have been first."""
        if self._is_order(workorder):
            self._check_order_open(workorder)
        elif workorder.state != "done":
            self._check_open(workorder)
        self._order_of(workorder)._pan_sync_checks()
        check = self.env["pan.quality.check"].browse(
            [i for i in [op.get("step")] if isinstance(i, int)]
        )
        if check.sudo().exists().replaced_by_id:
            raise Refused(
                "changed",
                self.env._("%s was checked again in the meantime.", check.sudo().title),
            )
        if check.sudo() not in self._checks(workorder):
            raise Refused("gone", self.env._("This step is not there any more."))
        return check

    @api.model
    def _op_step(self, workorder, op, employee, age):
        check = self._check_of(workorder, op)
        if check.sudo().state != "none":
            raise Refused(
                "changed",
                self.env._(
                    "%(step)s was done already, by %(name)s.",
                    step=check.sudo().title,
                    name=check.sudo()._answered_by(),
                ),
            )
        picture = op.get("picture")
        try:
            check._answer(
                op.get("result"),
                op.get("measure"),
                picture if isinstance(picture, str) else None,
                str(op.get("note") or "")[:5000],
                confirmed="confirm_measure" in self._yes(op),
                answers=op.get("answers"),
                employee_id=employee.id,
            )
        except OutsideLimits as outside:
            raise Ask(
                str(outside),
                [
                    {"key": "correct_measure", "label": self.env._("Correct Measure")},
                    {"key": "confirm_measure", "label": self.env._("Confirm Measure")},
                ],
            ) from None

    @api.model
    def _op_again(self, workorder, op, employee, age):
        self._check_of(workorder, op).action_check_again()

    @api.model
    def _op_location(self, workorder, op, employee, age):
        location = self._readable("stock.location", op.get("location"))
        self._check_of(workorder, op)._set_failure_location(
            location, op.get("quantity") or 0, op.get("lots")
        )

    @api.model
    def _after_failed(self, workorder, op, lots):
        if op.get("failed_to") != "alert":
            return super()._after_failed(workorder, op, lots)
        text = self._failed_text(workorder, lots)
        workorder.production_id.message_post(body=text)
        return self._make_alert(workorder, text)

    @api.model
    def _op_alert(self, workorder, op, employee, age):
        """Something is wrong, also when no step asks about it."""
        title = str(op.get("title") or "").strip()[:200]
        if not title:
            raise Refused("title", self.env._("Say what is wrong."))
        check = self._checks(workorder).filtered(lambda c: c.id == op.get("step"))
        picture = op.get("picture")
        if picture:
            self.env["pan.quality.check"]._check_picture(picture)
        self._make_alert(workorder, title, check, picture)

    @api.model
    def _make_alert(self, workorder, title, check=None, picture=None):
        check = check or self.env["pan.quality.check"].sudo()
        production = self._order_of(workorder)
        workorder = self._workorder_of(workorder)
        self.env["pan.quality.alert"].create(
            {
                "title": title,
                "check_id": check.id,
                "team_id": check.team_id.id,
                "product_id": production.product_id.id,
                "production_id": production.id,
                "workorder_id": workorder.id,
                "workcenter_id": workorder.workcenter_id.id,
                "company_id": production.company_id.id,
                "picture": picture or False,
            }
        )
