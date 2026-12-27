# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import PlmCommon


@tagged("post_install", "-at_install")
class TestForged(PlmCommon):
    """What only the buttons write does not come from the defaults in a call either."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        company = cls.env["res.company"].create({"name": "Other"})
        cls.secret = cls.env["product.product"].create({"name": "Secret"})
        cls.theirs = cls.env["mrp.bom"].create(
            {
                "product_tmpl_id": cls.env["product.template"]
                .create({"name": "Theirs", "company_id": company.id})
                .id,
                "company_id": company.id,
                "bom_line_ids": [
                    (0, 0, {"product_id": cls.secret.id, "product_qty": 7})
                ],
            }
        )

    def _create(self, **defaults):
        context = {f"default_{name}": value for name, value in defaults.items()}
        return (
            self.env["pan.plm.change"]
            .with_user(self.engineer)
            .with_context(**context)
            .create(
                {
                    "name": "Forged",
                    "type_id": self.type.id,
                    "product_tmpl_id": self.table.product_tmpl_id.id,
                    "bom_id": self.bom.id,
                }
            )
        )

    def test_state(self):
        change = self._create(
            state="done",
            done_date=fields.Datetime.now(),
            version=9,
            number="X1",
            has_conflict=True,
            fingerprint="x",
        )
        self.assertEqual((change.state, change.version), ("draft", 0))
        self.assertFalse(change.done_date or change.has_conflict)
        self.assertNotEqual(change.number, "X1")
        self.assertNotEqual(change.fingerprint, "x")

    def test_version_of_somebody_else(self):
        base = {"bom": {}, "component": {}}
        change = self._create(state="progress", new_bom_id=self.theirs.id, base=base)
        self.assertFalse(change.new_bom_id or change.base or change.line_ids)
        change = self._create(source_bom_id=self.theirs.id)
        self.assertFalse(change.source_bom_id)
        change.action_start()
        self.assertEqual(
            change.new_bom_id.bom_line_ids.product_id, self.wood | self.screw
        )

    def test_not_on_the_screen_either(self):
        """What a form asks before it is saved is worked out with all rights."""
        Change = self.env["pan.plm.change"].with_user(self.engineer)
        forged = {
            "state": "progress",
            "new_bom_id": self.theirs.id,
            "base": {"bom": {}, "component": {}},
        }
        spec = {
            "state": {},
            "bom_id": {},
            "name": {},
            "line_ids": {"fields": {"name": {}, "new_value": {}}},
        }
        context = {f"default_{name}": value for name, value in forged.items()}
        for change in (Change, self._change().with_user(self.engineer)):
            for answer in (
                change.onchange({**forged, "name": "x"}, ["name"], spec),
                change.onchange({**forged, "bom_id": self.bom.id}, ["bom_id"], spec),
                change.with_context(**context).onchange({}, [], spec),
            ):
                self.assertNotIn("Secret", str(answer))
        answer = Change.with_context(**context).onchange({}, [], spec)
        self.assertEqual(answer["value"]["state"], "draft")

    def test_lines_of_the_dialog(self):
        """What is in the dialog of Up to Date is what there is to choose, whatever is written in it."""
        self._role(self.new, self.approver)
        change = self._change()
        new = change.new_bom_id
        Wizard = self.env["pan.plm.update.wizard"].with_user(self.engineer)
        forged = {"kind": "bom", "key": "bom", "field_name": "active", "use": "theirs"}
        wizard = Wizard.create(
            {
                "change_id": change.id,
                "seen": change._current_state(),
                "line_ids": [(0, 0, forged)],
            }
        )
        with self.assertRaises(UserError):
            wizard.action_confirm()
        self._line(self.bom, self.wood).product_qty = 6
        wizard = Wizard.browse(change.action_up_to_date()["res_id"])
        for vals in (
            {"line_ids": [(0, 0, forged)]},
            {"line_ids": [(1, wizard.line_ids.id, forged)]},
            {"line_ids": [(5, 0, 0)]},
        ):
            with self.assertRaises(UserError), self.env.cr.savepoint():
                wizard.write(vals)
                wizard.action_theirs()
        self.assertFalse(new.active)
        self.assertEqual(self._line(new, self.wood).product_qty, 4)
        wizard.action_theirs()
        self.assertEqual(self._line(new, self.wood).product_qty, 6)
        self.assertFalse(new.active)

    def test_approval(self):
        """The server makes the approvals, in the call of whoever moves the change on."""
        self._role(self.review, self.approver)
        change = self._change()
        change.with_context(
            default_answer="approved", default_fingerprint=change.fingerprint
        ).stage_id = self.review
        self.assertEqual(change.approval_ids.state, "open")
        with self.assertRaises(UserError):
            change.stage_id = self.ready

    def test_two_that_say_they_are_one(self):
        """A component that says it is a copy of the wood is not left out of what changed."""
        change = self._change()
        new = change.new_bom_id
        wood = self._line(new, self.wood)
        Line = self.env["mrp.bom.line"].with_user(self.engineer)
        vals = {"bom_id": new.id, "product_id": self.glue.id, "product_qty": 1}
        for line in (
            Line.create({**vals, "pan_origin_ref": wood.pan_origin_ref}),
            Line.with_context(default_pan_origin_ref=wood.pan_origin_ref).create(vals),
        ):
            self.assertFalse(line.pan_origin_ref)
            with self.assertRaises(UserError):
                line.pan_origin_ref = wood.pan_origin_ref
        self.assertEqual(
            change.line_ids.mapped(lambda x: (x.action, x.name)),
            [("add", "Glue"), ("add", "Glue")],
        )

    def test_two_files_that_say_they_are_one(self):
        change = self._change()
        Document = self.env["product.document"].with_user(self.engineer)
        file = {"res_model": change._name, "res_id": change.id, "raw": b"x"}
        first = Document.create({**file, "name": "one.txt"})
        second = Document.create(
            {**file, "name": "two.txt", "pan_origin_ref": first.id}
        )
        self.assertFalse(second.pan_origin_ref)
        for vals in ({"pan_origin_ref": first.id}, {"pan_change_id": False}):
            with self.assertRaises(UserError):
                second.write(vals)
        self.assertEqual(change.line_ids.mapped("name"), ["one.txt", "two.txt"])

    def test_bill_of_materials(self):
        change = self._change()
        own = {"pan_version": 9, "pan_change_id": change.id}
        Bom = self.env["mrp.bom"].with_user(self.manager)
        vals = {"product_tmpl_id": self.table.product_tmpl_id.id}
        context = {f"default_{name}": value for name, value in own.items()}
        for bom in (
            Bom.create({**vals, **own}),
            Bom.with_context(**context).create(vals),
        ):
            self.assertEqual(bom.pan_version, 1)
            self.assertFalse(bom.pan_change_id)

    def test_apply_on_a_date_is_not_forged(self):
        change = self._create(
            state="scheduled",
            effectivity="date",
            effectivity_date=fields.Datetime.now() - timedelta(days=1),
        )
        self.env["pan.plm.change"]._cron_apply()
        self.assertEqual(change.state, "draft")
        self.assertTrue(self.bom.active)
