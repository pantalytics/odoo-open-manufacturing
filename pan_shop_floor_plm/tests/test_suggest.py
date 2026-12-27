# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import base64
import io

from PIL import Image

from odoo.addons.pan_shop_floor.tests.common import ShopFloorCommon
from odoo.exceptions import AccessError
from odoo.tests import new_test_user, tagged


def png():
    stream = io.BytesIO()
    Image.new("RGB", (20, 10), "red").save(stream, "PNG")
    return base64.b64encode(stream.getvalue()).decode()


@tagged("post_install", "-at_install")
class TestSuggest(ShopFloorCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.engineer = new_test_user(
            cls.env, "sf_engineer", "pan_plm.group_user", tz="UTC"
        )
        cls.bom = cls.env["mrp.bom"].search(
            [("product_tmpl_id", "=", cls.table.product_tmpl_id.id)]
        )
        cls.sawing = cls.bom.operation_ids[0]
        # Works without Quality; what it adds is tested when it is there.
        cls.quality = "pan_point_ids" in cls.sawing._fields

    def _changes(self):
        return self.env["pan.plm.change"].search([("bom_id", "=", self.bom.id)])

    def _seen(self, change):
        return change.with_user(self.engineer).suggestion_ids.mapped(
            lambda s: (s.kind, s.name, s.note or "", s.operation, s.by)
        )

    def _move_on(self, change):
        change.stage_id = change._stages()[1]

    def test_an_order_without_work_orders(self):
        """It has no operation to say something about, and is worked on as always."""
        order = self.env["mrp.production"].create(
            {"product_id": self.table.id, "bom_id": self.bom.id, "product_qty": 2}
        )
        order.workorder_ids.unlink()
        order.action_confirm()
        self.ok(order, "note", text="Looks good")
        [seen] = self.last["workorders"]
        self.assertFalse(seen["can_suggest"])
        self.refused("unknown", order, "suggest", what="text", note="Turn it")
        self.assertFalse(self._changes())

    def test_text_about_the_operation(self):
        saw = self._order().workorder_ids[0]
        note = "Turn the wood first.\nIt splinters <b>less</b>."
        self.ok(saw, "suggest", what="text", note=note, picture=png())
        change = self._changes()
        self.assertEqual(
            self._seen(change),
            [("text", "Turn the wood first.", note, "Sawing", self.operator.name)],
        )
        self.assertEqual(change.name, "Sawing: Turn the wood first.")
        self.assertEqual(
            (change.state, change.production_id), ("draft", saw.production_id)
        )
        self.assertFalse(change.user_id)
        self.assertTrue(change.suggestion_ids.picture)
        with self.assertRaises(AccessError):
            change.with_user(self.operator).name = "Mine"
        with self.assertRaises(AccessError):
            change.suggestion_ids.with_user(self.operator).name = "Mine"

    def test_one_change_collects(self):
        """Until an engineer moves it on. Then the next one starts another."""
        one, two = self._order().workorder_ids[0], self._order().workorder_ids[1]
        self.ok(one, "suggest", what="text", note="First")
        self.ok(two, "suggest", what="text", note="Second", user=self.operator_2)
        change = self._changes()
        self.assertEqual(change.suggestion_ids.mapped("name"), ["First", "Second"])
        if change.state == "draft":
            change.action_start()
        self._move_on(change)
        self.ok(one, "suggest", what="text", note="Third")
        self.assertEqual(len(self._changes()), 2)
        self.assertEqual(len(change.suggestion_ids), 2)

    def test_not_on_a_change_of_an_engineer(self):
        theirs = self.env["pan.plm.change"].create(
            {
                "name": "Theirs",
                "product_tmpl_id": self.bom.product_tmpl_id.id,
                "bom_id": self.bom.id,
            }
        )
        self.ok(self._order().workorder_ids[0], "suggest", what="text", note="First")
        self.assertFalse(theirs.suggestion_ids)
        self.assertEqual(len(self._changes()), 2)

    def test_sent_twice(self):
        saw = self._order().workorder_ids[0]
        for _time in range(2):
            self.ok(saw, "suggest", what="text", note="First", uid="suggest-twice")
        self.assertEqual(len(self._changes().suggestion_ids), 1)

    def test_after_done(self):
        """It waited on a tablet without network while a colleague finished the order."""
        saw = self._order().workorder_ids[0]
        self.ok(saw, "done", qty=5, seen=0)
        self.ok(saw, "suggest", what="text", note="First", age=3600)
        self.assertEqual(len(self._changes()), 1)

    def test_order_of_an_old_version(self):
        saw = self._order().workorder_ids[0]
        change = self.env["pan.plm.change"].create(
            {
                "name": "Next",
                "product_tmpl_id": self.bom.product_tmpl_id.id,
                "bom_id": self.bom.id,
            }
        )
        change.action_start()
        change.stage_id = change._stages().filtered("allow_apply")[:1]
        change.action_apply()
        self.ok(saw, "suggest", what="new", title="Look")
        made = self.env["pan.plm.change"].search([("suggestion_ids", "!=", False)])
        self.assertEqual(made.bom_id, change.new_bom_id)
        if self.quality:
            self.assertEqual(
                made.new_bom_id.operation_ids[0].pan_point_ids.title, "Look"
            )

    def test_what_a_device_may_not(self):
        saw = self._order().workorder_ids[0]
        self.refused("title", saw, "suggest", what="text", note="  ")
        self.refused("title", saw, "suggest", what="new", title="", note="Look")
        self.refused("unknown", saw, "suggest", what="bom", title="x")
        self.refused("unknown", saw, "suggest", title="x")
        self.refused("gone", saw, "suggest", what="step", step=0, note="x")
        text = base64.b64encode(b"<svg onload='x()'/>").decode()
        for picture in (text, "?", 5, ["x"]):
            self.refused(
                "picture", saw, "suggest", what="text", note="x", picture=picture
            )
        company = self.env["res.company"].create({"name": "Other"})
        stranger = new_test_user(
            self.env,
            "sf_stranger",
            "mrp.group_mrp_user",
            company_id=company.id,
            company_ids=[(6, 0, company.ids)],
        )
        self.refused("gone", saw, "suggest", what="text", note="x", user=stranger)
        self.assertFalse(self._changes())

    def test_no_bill_of_materials(self):
        order = self._order()
        order.bom_id = False
        self.refused("gone", order.workorder_ids[0], "suggest", what="text", note="x")
        payload = self.floor().workorder(order.workorder_ids[0].id)
        self.assertFalse(payload["can_suggest"])

    def test_who_was_asked_still_is(self):
        """An order that goes to the new version gets other work orders."""
        order = self._order()
        person = self.env["hr.employee"].create({"name": "Ann"})
        order.workorder_ids[0].pan_assigned_employee_ids = person
        change = self.env["pan.plm.change"].create(
            {
                "name": "Next",
                "product_tmpl_id": self.bom.product_tmpl_id.id,
                "bom_id": self.bom.id,
            }
        )
        change.action_start()
        change.stage_id = change._stages().filtered("allow_apply")[:1]
        change.action_apply()
        old = order.workorder_ids
        order.action_pan_new_version()
        self.assertFalse(old & order.workorder_ids)
        self.assertEqual(
            order.workorder_ids.mapped(lambda w: (w.name, w.pan_assigned_employee_ids)),
            [("Sawing", person), (self.bom.operation_ids[1].name, person.browse())],
        )

    def test_who_was_asked_for_a_kit(self):
        frame, bolt = self.env["product.product"].create(
            [{"name": "Frame"}, {"name": "Bolt"}]
        )
        self.env["mrp.bom"].create(
            {
                "product_tmpl_id": frame.product_tmpl_id.id,
                "type": "phantom",
                "bom_line_ids": [(0, 0, {"product_id": bolt.id})],
                "operation_ids": [
                    (
                        0,
                        0,
                        {
                            "name": "Weld",
                            "workcenter_id": self.sawing.workcenter_id.id,
                        },
                    )
                ],
            }
        )
        self.bom.bom_line_ids = [(0, 0, {"product_id": frame.id})]
        order = self._order()
        person = self.env["hr.employee"].create({"name": "Ann"})
        weld = order.workorder_ids.filtered(lambda w: w.name == "Weld")
        weld.pan_assigned_employee_ids = person
        self._next_version()
        order.action_pan_new_version()
        weld = order.workorder_ids.filtered(lambda w: w.name == "Weld")
        self.assertEqual(weld.pan_assigned_employee_ids, person)

    def _next_version(self):
        change = self.env["pan.plm.change"].create(
            {
                "name": "Next",
                "product_tmpl_id": self.bom.product_tmpl_id.id,
                "bom_id": self.bom.id,
            }
        )
        change.action_start()
        change.stage_id = change._stages().filtered("allow_apply")[:1]
        change.action_apply()

    # -- a step ---------------------------------------------------------------------------------

    def test_new_step(self):
        saw = self._order().workorder_ids[0]
        self.ok(saw, "suggest", what="new", title="Look", note="a < b", picture=png())
        change = self._changes()
        self.assertEqual(self._seen(change)[0][:3], ("new", "Look", "a < b"))
        if not self.quality:
            self.assertEqual(change.state, "draft")
            return
        self.assertFalse(self.sawing.pan_point_ids, "production goes on")
        self.assertEqual(change.state, "progress")
        step = change.new_bom_id.operation_ids[0].pan_point_ids
        self.assertEqual((step.title, step.test_type), ("Look", "instructions"))
        self.assertIn("a &lt; b", step.note)
        picture = self.env["ir.attachment"].search(
            [("res_model", "=", step._name), ("res_id", "=", step.id)]
        )
        self.assertIn(f"/web/image/{picture.id}", step.note)
        self.assertTrue(picture.with_user(self.operator_2).raw)
        self.assertEqual(
            change.line_ids.mapped(lambda x: (x.kind, x.action, x.name)),
            [("step", "add", "Look")],
        )
        # Nothing of what a colleague suggested gets lost.
        self.ok(saw, "suggest", what="new", title="Listen")
        steps = change.new_bom_id.operation_ids[0].pan_point_ids
        self.assertEqual(steps.mapped("title"), ["Look", "Listen"])

    def test_change_a_step(self):
        if not self.quality:
            return
        point = self.env["pan.quality.point"].create(
            {
                "title": "Length",
                "operation_id": self.sawing.id,
                "test_type": "pass_fail",
                "note": "<p>Use the ruler</p>",
            }
        )
        saw = self._order().workorder_ids[0]
        step = self.floor().workorder(saw.id)["steps"][0]["id"]
        self.refused("title", saw, "suggest", what="step", step=step)
        self.ok(saw, "suggest", what="step", step=step, note="Measure twice")
        change = self._changes()
        self.assertEqual(self._seen(change)[0][:3], ("step", "Length", "Measure twice"))
        new = change.new_bom_id.operation_ids[0].pan_point_ids
        self.assertIn("Use the ruler", new.note)
        self.assertIn("Measure twice", new.note)
        self.assertNotIn("Measure twice", point.note)
        self.assertEqual(
            change.line_ids.mapped(lambda x: (x.kind, x.action, x.field_name)),
            [("step", "update", "note")],
        )
        # A step of another work order is none of this one.
        paint = saw.production_id.workorder_ids[1]
        self.refused("gone", paint, "suggest", what="step", step=step, note="x")

    def test_approved_again(self):
        """What comes in after an approval is not approved."""
        kind = self.env["pan.plm.type"].search([], limit=1)
        change = self.env["pan.plm.change"].new({"type_id": kind.id})
        first = change._stages()[:1]
        self.env["pan.plm.role"].create(
            {"name": "All", "stage_id": first.id, "user_ids": self.engineer.ids}
        )
        saw = self._order().workorder_ids[0]
        self.ok(saw, "suggest", what="new", title="Look")
        change = self._changes()
        if not self.quality:
            return
        seen = change.with_user(self.engineer).with_context(pan_seen=change.fingerprint)
        seen.action_approve()
        self.assertTrue(change.is_approved)
        self.ok(saw, "suggest", what="new", title="Listen")
        self.assertFalse(change.is_approved)
