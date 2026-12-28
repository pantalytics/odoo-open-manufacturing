# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import hmac as hmac_module
import time

from odoo import api, models
from odoo.exceptions import AccessError, UserError
from odoo.tools.misc import hmac

from .shop_floor import Refused

DAY = 24 * 3600
SCOPE = "pan-shop-floor-operator"


class PanShopFloor(models.AbstractModel):
    """Who stands at the tablet. The user of Odoo is the tablet then, and the operator an employee: known by a badge
    or a PIN once, and after that by a pass the server signed."""

    _inherit = "pan.shop.floor"

    @api.model
    def _companies_with_sign_in(self):
        return self.env.companies.sudo().filtered("pan_shop_floor_sign_in")

    @api.model
    def _companies_here(self, center=None):
        """Whose employees can sign in: of the work center, or on the first screen of every company that asks it."""
        if center:
            return center.company_id
        return self._companies_with_sign_in() or self.env.company

    @api.model
    def operators(self, workcenter_id=None):
        """Who can be chosen here. The PIN is asked after that."""
        self._check_user()
        center = self._readable("mrp.workcenter", workcenter_id)
        companies = self._companies_here(center)
        # When all of them are archived everybody is shown: who signs in reads why it is closed.
        employees = center and center.sudo().pan_employee_ids.filtered("active")
        if not employees:
            employees = (
                self.env["hr.employee"]
                .sudo()
                .search([("company_id", "in", companies.ids)], limit=500)
            )
        employees = employees.filtered(lambda e: e.company_id in companies)
        return [
            {"id": employee.id, "name": employee.name, "pin": bool(employee.pin)}
            for employee in employees.sorted("name")
        ]

    @api.model
    def can_set_pin(self):
        self._check_user()
        return self.env.user.has_group("mrp.group_mrp_manager")

    @api.model
    def set_pin(self, employee_id, pin):
        """A first PIN, at the tablet. Another one than there is: on the employee."""
        if not self.can_set_pin():
            raise AccessError(self.env._("Only for managers of Manufacturing."))
        employee = (
            self.env["hr.employee"]
            .sudo()
            .search(
                [
                    ("id", "=", int(employee_id or 0)),
                    ("company_id", "in", self.env.companies.ids),
                ]
            )
        )
        pin = str(pin or "")
        if not employee or employee.pin:
            return self._no_entry(self.env._("Change the PIN on the employee."))
        if not (pin.isascii() and pin.isdigit() and len(pin) >= 4):
            return self._no_entry(self.env._("A PIN has at least 4 digits."))
        employee.pin = pin
        return {"ok": True}

    @api.model
    def sign_in(self, badge=None, employee_id=None, pin=None):
        """A pass for a badge, or for a name with its PIN. A wrong one is an answer and no error: it has to be
        counted, and an error would take that back."""
        self._check_user()
        Tries = self.env["pan.shop.floor.try"]
        tries = Tries._of(self.env.user)
        Employee = self.env["hr.employee"].sudo()
        own = [("company_id", "in", self.env.companies.ids)]
        if badge:
            employee = Employee.search([*own, ("barcode", "=", str(badge))], limit=1)
            right = bool(employee)
            message = self.env._("Unknown badge.")
        else:
            employee = Employee.search([*own, ("id", "=", int(employee_id or 0))])
            message = self.env._("Wrong PIN.")
            if employee:
                tries |= Tries._of(employee)
            right = bool(employee.pin) and hmac_module.compare_digest(
                employee.pin.encode(), str(pin or "").encode()
            )
        minutes = tries._minutes_to_wait()
        if minutes:
            return self._no_entry(
                self.env._("Too many tries. Wait %s min.", minutes), wait=minutes
            )
        if employee and not badge and not employee.pin:
            # Without a PIN a name is not proof of anything: a badge, or a PIN on the employee first.
            return self._no_entry(
                self.env._("%s has no PIN. Use the badge.", employee.name)
            )
        if not right:
            tries._wrong()
            return self._no_entry(message)
        # Not those of the tablet: signing in yourself does not give new guesses at somebody else.
        tries.filtered("employee_id")._right()
        return {
            "ok": True,
            "operator": {"id": employee.id, "name": employee.name},
            "pass": self._make_pass(employee),
        }

    @api.model
    def _no_entry(self, message, **values):
        return {"ok": False, "message": message, **values}

    @api.model
    def clocks(self, operator=None):
        """The work orders whose time runs for who stands here."""
        self._check_user()
        employee = self._holder(operator)
        if not employee:
            return []
        return self._clocks_of(
            self.env["mrp.workcenter.productivity"].search(
                [
                    ("date_end", "=", False),
                    ("workorder_id", "!=", False),
                    ("pan_employee_id", "=", employee.id),
                ]
            )
        )

    @api.model
    def _clocks_of(self, times):
        return [
            {
                "id": workorder.id,
                "name": workorder.name,
                "order": workorder.production_id.name,
                "workcenter": workorder.workcenter_id.name,
            }
            for workorder in times.workorder_id
        ]

    @api.model
    def sign_out(self, operator=None):
        """This pass is over. Taps that were made before still count."""
        self._check_user()
        self._pass(operator)._end()
        return True

    @api.model
    def _sign(self, number, until):
        return hmac(self.env(su=True), SCOPE, (self.env.uid, int(number), int(until)))

    @api.model
    def _make_pass(self, employee):
        until = int(time.time()) + DAY
        row = (
            self.env["pan.shop.floor.pass"]
            .sudo()
            .create(
                {"user_id": self.env.uid, "employee_id": employee.id, "until": until}
            )
        )
        return f"{row.id}.{until}.{self._sign(row.id, until)}"

    @api.model
    def _pass(self, operator):
        """The sign in that belongs to what the tablet holds."""
        Pass = self.env["pan.shop.floor.pass"].sudo()
        try:
            number, until, sign = str(operator or "").split(".")
            number, until = int(number), int(until)
        except ValueError:
            return Pass
        if not hmac_module.compare_digest(
            self._sign(number, until).encode(), sign.encode()
        ):
            return Pass
        return Pass.browse(number).exists()

    @api.model
    def _holder(self, operator, age=0):
        """The employee of a pass, whatever the company.

        `age`: the pass had to be good when the tap was made, not when the network came back.
        """
        known = self._pass(operator)
        if known and known._is_good(time.time() - age):
            return known.employee_id
        return self.env["hr.employee"].sudo()

    @api.model
    def _employee(self, operator, age=0, strict=True):
        """The employee who stands here, for the company that is active: `self` is with the company of the work center.
        Without Operators Sign In that is the employee of the user, if any."""
        if not self.env.company.pan_shop_floor_sign_in:
            return self.env.user.employee_id.sudo()
        employee = self._holder(operator, age)
        if employee.company_id == self.env.company:
            return employee
        if strict:
            raise Refused("operator", self.env._("Sign in first."))
        return employee.browse()

    @api.model
    def _is_allowed(self, center, employee):
        allowed = center.sudo().pan_employee_ids
        return not allowed or employee in allowed

    @api.model
    def _not_allowed_text(self, center, employee):
        if not center.sudo().pan_employee_ids.filtered("active"):
            return self.env._(
                "Nobody can work at %s: its Allowed Operators are archived. A manager can change them on the work center.",
                center.name,
            )
        return self.env._(
            "%(name)s cannot work at %(workcenter)s.",
            name=employee.name or self.env.user.name,
            workcenter=center.name,
        )

    @api.model
    def _why_not_allowed(self, center, employee):
        """Why who stands here cannot work here. Nothing as long as nobody signed in: that comes first."""
        if self._is_allowed(center, employee) or (
            self.env.company.pan_shop_floor_sign_in and not employee
        ):
            return ""
        return self._not_allowed_text(center, employee)


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    @api.ondelete(at_uninstall=False)
    def _unlink_except_only_allowed(self):
        """A work center without Allowed Operators is open to everybody: that is for a manager to say."""
        centers = (
            self.env["mrp.workcenter"]
            .sudo()
            .with_context(active_test=False)
            .search([("pan_employee_ids", "in", self.ids)])
        )
        closed = centers.filtered(lambda c: c.pan_employee_ids <= self)
        if closed:
            raise UserError(
                self.env._(
                    "Nobody else is an Allowed Operator of %s. Change it on the work center first.",
                    ", ".join(closed.mapped("name")),
                )
            )

    def write(self, vals):
        ends = self.browse()
        if {"pin", "barcode", "active", "company_id"} & vals.keys():
            ends = self.sudo().filtered(
                lambda e: any(
                    e._fields[name].convert_to_write(e[name], e) != vals[name]
                    for name in ("pin", "barcode", "active", "company_id")
                    if name in vals
                )
            )
        result = super().write(vals)
        if ends:
            self.env["pan.shop.floor.pass"].sudo().search(
                [("employee_id", "in", ends.ids), ("ended", "=", False)]
            )._end()
        return result
