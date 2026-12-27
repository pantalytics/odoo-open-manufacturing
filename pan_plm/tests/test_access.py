# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.exceptions import AccessError
from odoo.tests import Form, new_test_user, tagged

from .common import PlmCommon


@tagged("post_install", "-at_install")
class TestAccess(PlmCommon):
    def test_engineer_writes_only_the_new_version(self):
        change = self._change()
        new = change.new_bom_id.with_user(self.engineer)
        self._line(new, self.wood).product_qty = 5
        new.write(
            {"bom_line_ids": [(0, 0, {"product_id": self.glue.id, "product_qty": 1})]}
        )
        new.operation_ids[0].time_cycle_manual = 3
        self._line(new, self.glue).unlink()
        current = self.bom.with_user(self.engineer)
        for write in (
            lambda: current.write({"product_qty": 2}),
            lambda: current.bom_line_ids[0].write({"product_qty": 2}),
            lambda: current.bom_line_ids[0].unlink(),
            lambda: current.operation_ids[0].write({"time_cycle_manual": 2}),
            lambda: (
                self.env["mrp.bom.line"]
                .with_user(self.engineer)
                .create({"bom_id": self.bom.id, "product_id": self.glue.id})
            ),
            lambda: self._line(new, self.wood).write({"bom_id": self.bom.id}),
        ):
            with self.assertRaises(AccessError):
                write()
        change.stage_id = self.ready
        change.action_apply()
        with self.assertRaises(AccessError):
            self._line(new, self.wood).product_qty = 6

    def test_manufacturing_manager_keeps_all(self):
        self.manager.group_ids += self.env.ref("pan_plm.group_user")
        self.bom.with_user(self.manager).bom_line_ids[0].product_qty = 3
        self.assertEqual(self.bom.bom_line_ids[0].product_qty, 3)

    def test_operator(self):
        change = self._change()
        self.assertEqual(change.with_user(self.operator).name, "Stronger")
        for act in ("action_start", "action_apply", "action_cancel", "action_approve"):
            with self.assertRaises(AccessError):
                getattr(change.with_user(self.operator), act)()
        self.bom.with_user(self.operator).read(["display_name", "pan_version"])

    def test_other_company(self):
        company = self.env["res.company"].create({"name": "Other"})
        stranger = new_test_user(
            self.env,
            "plm-stranger",
            groups="pan_plm.group_manager",
            company_id=company.id,
            company_ids=[(6, 0, company.ids)],
        )
        change = self._change()
        self.assertFalse(
            self.env["pan.plm.change"]
            .with_user(stranger)
            .search([("id", "=", change.id)])
        )
        with self.assertRaises(AccessError):
            change.with_user(stranger).read(["name"])

    def test_forms(self):
        Change = self.env["pan.plm.change"].with_user(self.engineer)
        with Form(Change) as form:
            form.name = "By hand"
            form.type_id = self.type
            form.product_tmpl_id = self.table.product_tmpl_id
            self.assertEqual(form.bom_id, self.bom)
        change = form.record
        change.action_start()
        with Form(change.new_bom_id.with_user(self.engineer)) as form:
            with form.bom_line_ids.edit(0) as line:
                line.product_qty = 7
        self.assertEqual(change.line_ids.new_value, "7")

    def test_form_of_an_operator(self):
        """The bill of materials and the order link to the change: who opens those can open it."""
        self._role(self.review, self.approver)
        change = self._change(tag_ids=[(0, 0, {"name": "Urgent"})])
        change.stage_id = self.review
        self._line(change.new_bom_id, self.wood).product_qty = 5
        for user in (self.operator, self.manager):
            self.env.flush_all()
            self.env.invalidate_all()
            with self.assertRaises(AccessError):
                change.with_user(user).name = "Mine"
            form = Form(change.with_user(user))
            self.assertEqual(form.type_id.display_name, "Test")
            self.assertEqual(form.stage_id.display_name, "Review")
            self.assertEqual(form.tag_ids[:].mapped("name"), ["Urgent"])
            self.assertEqual(len(form.approval_ids), 1)
            self.assertEqual(len(form.line_ids), 1)
            for kind in ("type", "stage", "role", "tag", "approval"):
                records = self.env[f"pan.plm.{kind}"].with_user(user).search([])
                self.assertTrue(records, kind)
                with self.assertRaises(AccessError):
                    records[:1].check_access("write")
