# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import base64
import math

from odoo import fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import float_round
from odoo.tools.mimetypes import guess_mimetype

PICTURES = ("image/jpeg", "image/png", "image/webp", "image/gif")


class PanQualityCheck(models.Model):
    """How a check gets its result, and what can happen after a failed one."""

    _inherit = "pan.quality.check"

    # -- answers -------------------------------------------------------------------------------

    def _judge(self, result=None, measure=None, picture=None):
        """Pass or fail, from what was given. What is missing is said, never filled in."""
        self.ensure_one()
        if self.test_type == "instructions":
            return "pass"
        if result == "fail":
            return "fail"
        if self.test_type == "measure":
            if (
                isinstance(measure, bool)
                or not isinstance(measure, int | float)
                or not math.isfinite(measure)
            ):
                raise UserError(self.env._("%s: enter the measure.", self.title))
            value = float_round(measure, precision_digits=6)
            low, high = (
                float_round(limit, precision_digits=6)
                for limit in (self.tolerance_min, self.tolerance_max)
            )
            return "pass" if low <= value <= high else "fail"
        if self.test_type == "picture":
            if not picture:
                raise UserError(self.env._("%s: take a picture.", self.title))
            return "pass"
        if result != "pass":
            raise UserError(self.env._("%s: choose Pass or Fail.", self.title))
        return "pass"

    def _check_picture(self, picture):
        try:
            content = base64.b64decode(picture, validate=False)
        except ValueError:
            content = b""
        if guess_mimetype(content) not in PICTURES:
            raise UserError(self.env._("This file is not a picture."))

    def _answer(self, result=None, measure=None, picture=None, note=None, **extra):
        """The only way to a result. `extra`: more values of the module that calls."""
        self._check_may_answer()
        self._refuse_answered()
        check = self.sudo()
        state = check._judge(result, measure, picture)
        if picture:
            self._check_picture(picture)
        vals = {
            "state": state,
            "picture": picture or False,
            "additional_note": (note or "").strip() or False,
            "user_id": self.env.uid,
            "control_date": fields.Datetime.now(),
            **extra,
        }
        if check.test_type == "measure" and measure is not None:
            vals.update(measure=measure, has_measure=True)
        check.write(vals)
        return state

    def action_pass(self):
        for check in self:
            check._answer("pass")
        return True

    def action_fail(self):
        for check in self:
            check._answer("fail")
        return True

    def action_check_again(self):
        """A new check beside this one. The old result stays."""
        self.ensure_one()
        self._check_may_answer()
        check = self.sudo()
        if check.replaced_by_id:
            raise UserError(
                self.env._("%s was checked again in the meantime.", check.display_name)
            )
        if check.state == "none":
            raise UserError(self.env._("%s is still to do.", check.display_name))
        again = check.copy({"is_manual": check.is_manual})
        if check.point_id:
            again.write(check.point_id._check_values())
        check.replaced_by_id = again
        check.message_post(
            body=self.env._("Checked again in %s", again.name),
        )
        return self.browse(again.id)

    def action_check_again_open(self):
        return self.action_check_again().action_open_wizard()

    def _accept(self, reason):
        """A quality manager lets it through although it failed."""
        self.ensure_one()
        if not self.env.user.has_group("pan_quality.group_manager"):
            raise AccessError(
                self.env._("Only a quality manager accepts a failed check.")
            )
        self._check_may_answer()
        check = self.sudo()
        reason = (reason or "").strip()
        if not reason:
            raise UserError(self.env._("Give a reason."))
        if check.state != "fail" or check.replaced_by_id or check.accepted_by_id:
            raise UserError(
                self.env._("%s: there is nothing to accept.", check.display_name)
            )
        check.write({"accepted_by_id": self.env.uid, "accepted_reason": reason})
        check.message_post(
            body=self.env._("Accepted: %s", reason),
        )

    def _set_good(self, quantity):
        """Of the goods that failed, these are good."""
        self.ensure_one()
        self._check_may_answer()
        check = self.sudo()
        if check.state != "fail" or check.replaced_by_id:
            raise UserError(self.env._("%s did not fail.", check.display_name))
        if quantity == check.good_qty:
            return
        check.good_qty = quantity
        check.message_post(
            body=self.env._(
                "Good: %s",
                f"{self._number_text(quantity)} {check.product_id.uom_id.name}",
            )
        )

    def _set_failure_location(self, location):
        """The goods of this failed check go somewhere else than planned."""
        self.ensure_one()
        self._check_may_answer()
        check = self.sudo()
        if check.state != "fail" or check.replaced_by_id:
            raise UserError(self.env._("%s did not fail.", check.display_name))
        if location not in check.point_id.failure_location_ids:
            raise UserError(
                self.env._(
                    "%s is not a failure location of this control point.",
                    location.sudo().display_name,
                )
            )
        check.failure_location_id = location
        check._send_to_failure_location()

    def _send_to_failure_location(self):
        """Also right before the goods move: a line may have been added, or its location changed back."""
        for check in self.sudo():
            if (
                check.state == "fail"
                and check.failure_location_id
                and not check.replaced_by_id
            ):
                lines = check._lines().filtered(
                    lambda line, check=check: (
                        line.state not in ("done", "cancel")
                        and line.location_dest_id != check.failure_location_id
                    )
                )
                lines.location_dest_id = check.failure_location_id
