# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.exceptions import AccessError
from odoo.tests import new_test_user, tagged

from .common import QualityCommon


@tagged("post_install", "-at_install")
class TestDialogs(QualityCommon):
    """A dialog names a check. Who may not read that check gets nothing of it, however the dialog is made."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_2 = cls.env["res.company"].create({"name": "Other"})
        cls.secret = (
            cls.env["pan.quality.check"]
            .sudo()
            .create(
                {
                    "title": "Secret",
                    "company_id": cls.company_2.id,
                    "product_id": cls.product.id,
                }
            )
        )
        cls._point()
        cls.mine = cls._receipt().pan_check_ids

    def _model(self, name, user=None):
        return self.env[name].with_user(user or self.worker)

    def test_create_with_a_check_of_another_company(self):
        secret, mine = self.secret.id, self.mine.id
        for name, vals in (
            ("check.wizard", {"check_id": secret, "check_ids": [(4, secret)]}),
            ("check.wizard", {"check_id": mine, "check_ids": [(4, secret)]}),
            ("failed.line", {"check_id": secret}),
            ("failed.wizard", {"line_ids": [(0, 0, {"check_id": secret})]}),
        ):
            with self.assertRaises(AccessError, msg=name):
                self._model(f"pan.quality.{name}").create(vals)
        with self.assertRaises(AccessError):
            self._model("pan.quality.accept.wizard", self.manager).create(
                {"check_id": secret, "reason": "x"}
            )

    def test_write_a_check_of_another_company(self):
        wizard = self._model("pan.quality.check.wizard").create(
            {"check_id": self.mine.id, "check_ids": [(4, self.mine.id)]}
        )
        line = self._model("pan.quality.failed.line").create({"check_id": self.mine.id})
        for dialog, vals in (
            (wizard, {"check_id": self.secret.id}),
            (wizard, {"check_ids": [(4, self.secret.id)]}),
            (line, {"check_id": self.secret.id}),
        ):
            with self.assertRaises(AccessError):
                dialog.write(vals)

    def test_onchange_with_a_check_of_another_company(self):
        """A dialog that is not saved computes the same fields."""
        for name, fields in (
            ("check.wizard", ("title", "note", "location_ids", "failed_unit")),
            ("failed.line", ("product_id", "quantity")),
        ):
            model = self._model(f"pan.quality.{name}")
            for field in fields:
                spec = {"check_id": {}, field: {}}
                with self.assertRaises(AccessError, msg=field):
                    model.onchange({"check_id": self.secret.id}, ["check_id"], spec)
                self.env.invalidate_all()

    def test_dialog_of_somebody_else(self):
        line = self._model("pan.quality.failed.line").create({"check_id": self.mine.id})
        colleague = new_test_user(self.env, "q_colleague", "stock.group_stock_user")
        with self.assertRaises(AccessError):
            line.with_user(colleague).read(["check_id"])
