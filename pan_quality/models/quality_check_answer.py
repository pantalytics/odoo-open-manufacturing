# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import base64
import math

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import float_round
from odoo.tools.mimetypes import guess_mimetype

PICTURES = ("image/jpeg", "image/png", "image/webp", "image/gif")


class OutsideLimits(UserError):
    """A measure outside the limits that nobody confirmed. Nothing is written: a screen asks, and answers again."""


class PanQualityCheck(models.Model):
    """How a check gets its result, and what can happen after a failed one."""

    _inherit = "pan.quality.check"

    # -- answers -------------------------------------------------------------------------------

    def _judge(self, result=None, measure=None, picture=None):
        """Pass or fail, from what was given. What is missing is said, never filled in."""
        self.ensure_one()
        if self.test_type == "instructions":
            return "pass"
        if result == "fail" and (self.test_type != "measure" or measure is None):
            return "fail"
        if self.test_type == "measure":
            if (
                isinstance(measure, bool)
                or not isinstance(measure, int | float)
                or not math.isfinite(measure)
            ):
                raise UserError(self.env._("%s: enter the measure.", self.title))
            if result == "fail":
                return "fail"
            if self.has_limits:
                low, high = self.tolerance_min, self.tolerance_max
                return "pass" if self._is_inside(measure, low, high) else "fail"
        if self.test_type == "picture":
            if not picture:
                raise UserError(self.env._("%s: take a picture.", self.title))
            return "pass"
        if result != "pass":
            raise UserError(self.env._("%s: choose Pass or Fail.", self.title))
        return "pass"

    @api.model
    def _is_limited(self, low, high):
        """Zero and zero is no limits, on a check and on a question of a worksheet."""
        return bool(low or high)

    @api.model
    def _is_inside(self, value, low, high):
        value, low, high = (
            float_round(one, precision_digits=6) for one in (value, low, high)
        )
        return low <= value <= high

    def _outside_limits(self, measure, extra):
        """What was measured outside the limits, one text for each. `extra`: as in `_answer`."""
        if self.test_type != "measure" or measure is None:
            return []
        return self._outside(
            measure, self.tolerance_min, self.tolerance_max, self.norm_unit
        )

    @api.model
    def _outside(self, measure, low, high, unit):
        if not self._is_limited(low, high) or self._is_inside(measure, low, high):
            return []
        measure, low, high = (
            f"{self._number_text(one)} {unit or ''}".strip()
            for one in (measure, low, high)
        )
        return [
            self.env._(
                "You measured %(measure)s and it should be between %(low)s and %(high)s.",
                measure=measure,
                low=low,
                high=high,
            )
        ]

    def _check_picture(self, picture):
        try:
            content = base64.b64decode(picture, validate=False)
        except ValueError:
            content = b""
        if guess_mimetype(content) not in PICTURES:
            raise UserError(self.env._("This file is not a picture."))

    def _answer(
        self,
        result=None,
        measure=None,
        picture=None,
        note=None,
        confirmed=False,
        **extra,
    ):
        """The only way to a result. `confirmed`: somebody said that a measure outside the limits is right.
        `extra`: more values of the module that calls."""
        self._check_may_answer()
        self._refuse_answered()
        check = self.sudo()
        state = check._judge(result, measure, picture)
        outside = [] if confirmed else check._outside_limits(measure, extra)
        if outside:
            raise OutsideLimits("\n".join(outside))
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
        again._ask_now()
        check.replaced_by_id = again
        # What failed is looked at again: until then it goes where it was planned.
        check._sent_lines()._pan_take_back()
        check.message_post(
            body=self.env._("Checked again in %s", again.name),
        )
        return self.browse(again.id)

    def _ask_now(self):
        """A copy asks what is asked by now."""
        if self.point_id:
            self.write(self.point_id._check_values())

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

    def _reject_picture(self, reason):
        """Somebody of Quality looked at the picture that was taken. Also when the document is closed: then only the
        result changes, and what happens to the goods is for who gets the alert."""
        self.ensure_one()
        self.check_access("read")
        if not self.env.su and not self.env.user.has_group("pan_quality.group_user"):
            raise AccessError(self.env._("Only for users of Quality."))
        check = self.sudo()
        document = check._document()
        if document:
            document._pan_touch()
        reason = (reason or "").strip()
        if not reason:
            raise UserError(self.env._("Give a reason."))
        if (
            check.test_type != "picture"
            or check.state != "pass"
            or check.replaced_by_id
        ):
            raise UserError(
                self.env._("%s: there is no picture to reject.", check.display_name)
            )
        check.state = "fail"
        check.message_post(body=self.env._("Picture rejected: %s", reason))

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
