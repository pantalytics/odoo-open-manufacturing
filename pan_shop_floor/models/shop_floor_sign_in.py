# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import hmac as hmac_module
import time

from odoo import api, models
from odoo.tools.misc import hmac

from .shop_floor import Refused

DAY = 24 * 3600
SCOPE = "pan-shop-floor-operator"


class PanShopFloor(models.AbstractModel):
    """Who stands at the tablet. The user of Odoo is the tablet then, and the operator an employee: known by a badge
    or a PIN once, and after that by a pass the server signed."""

    _inherit = "pan.shop.floor"

    @api.model
    def operators(self, workcenter_id=None):
        """Who can be chosen here. The PIN is asked after that."""
        self._check_user()
        center = self._readable("mrp.workcenter", workcenter_id)
        employees = center.sudo().pan_employee_ids if center else None
        if not employees:
            employees = (
                self.env["hr.employee"]
                .sudo()
                .search([("company_id", "=", self.env.company.id)], limit=500)
            )
        employees = employees.filtered(
            lambda e: e.active and e.company_id == self.env.company
        )
        return [
            {"id": employee.id, "name": employee.name, "pin": bool(employee.pin)}
            for employee in employees.sorted("name")
        ]

    @api.model
    def sign_in(self, badge=None, employee_id=None, pin=None):
        """A pass for a badge, or for a name with its PIN. A wrong one is an answer and no error: it has to be
        counted, and an error would take that back."""
        self._check_user()
        tries = self.env["pan.shop.floor.try"]._mine()
        if tries._is_waiting():
            return self._no_entry(self.env._("Too many tries. Wait a minute."))
        Employee = self.env["hr.employee"].sudo()
        own = [("company_id", "=", self.env.company.id)]
        if badge:
            employee = Employee.search([*own, ("barcode", "=", str(badge))], limit=1)
            message = self.env._("Unknown badge.")
        else:
            employee = Employee.search([*own, ("id", "=", int(employee_id or 0))])
            message = self.env._("Wrong PIN.")
            if employee and not employee.pin:
                # Without a PIN a name is not proof of anything: a badge, or a PIN on the employee first.
                return self._no_entry(
                    self.env._("%s has no PIN. Use the badge.", employee.name)
                )
            if not hmac_module.compare_digest(
                (employee.pin or "").encode(), str(pin or "").encode()
            ):
                employee = Employee
        if not employee:
            tries._wrong()
            return self._no_entry(message)
        tries._right()
        return {
            "ok": True,
            "operator": {"id": employee.id, "name": employee.name},
            "pass": self._make_pass(employee),
        }

    @api.model
    def _no_entry(self, message):
        return {"ok": False, "message": message}

    @api.model
    def _sign(self, employee_id, until):
        return hmac(
            self.env(su=True), SCOPE, (self.env.uid, int(employee_id), int(until))
        )

    @api.model
    def _make_pass(self, employee):
        until = int(time.time()) + DAY
        return f"{employee.id}.{until}.{self._sign(employee.id, until)}"

    @api.model
    def _employee(self, operator, age=0, strict=True):
        """The employee of a pass; without Operators Sign In the employee of the user, if any.

        `age`: the pass had to be good when the tap was made, not when the network came back.
        """
        if not self.env.company.pan_shop_floor_sign_in:
            return self.env.user.employee_id.sudo()
        nobody = self.env["hr.employee"].sudo()
        try:
            employee_id, until, sign = str(operator or "").split(".")
            employee_id, until = int(employee_id), int(until)
        except ValueError:
            employee_id = until = 0
            sign = ""
        good = employee_id and hmac_module.compare_digest(
            self._sign(employee_id, until), sign
        )
        if good and until > time.time() - age:
            employee = nobody.browse(employee_id).exists()
            if employee.active and employee.company_id == self.env.company:
                return employee
        if strict:
            raise Refused("operator", self.env._("Sign in first."))
        return nobody

    @api.model
    def _is_allowed(self, center, employee):
        allowed = center.sudo().pan_employee_ids
        return not allowed or employee in allowed
