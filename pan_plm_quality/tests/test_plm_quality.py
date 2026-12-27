# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.addons.pan_plm.tests.common import PlmCommon
from odoo.addons.pan_quality.tests.common import pdf
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged


@tagged("post_install", "-at_install")
class TestPlmQuality(PlmCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.cut = cls.bom.operation_ids[0]
        cls.read, cls.length = cls.env["pan.quality.point"].create(
            [
                {
                    "title": "Read",
                    "operation_id": cls.cut.id,
                    "test_type": "instructions",
                    "note": "<p>Goggles on</p>",
                },
                {
                    "title": "Length",
                    "operation_id": cls.cut.id,
                    "test_type": "measure",
                    "tolerance_min": 9,
                    "tolerance_max": 11,
                },
            ]
        )

    def _template(self, questions):
        return self.env["pan.quality.template"].create(
            {"name": "Inspection", "question_ids": questions}
        )

    def _steps(self, change):
        points = change.new_bom_id.operation_ids.pan_point_ids
        return points.with_user(self.engineer)

    def test_steps_in_what_changed(self):
        change = self._change()
        self.assertFalse(change.line_ids)
        steps = self._steps(change)
        self.assertEqual(steps.mapped("title"), ["Read", "Length"])
        read, length = steps
        read.note = "<p>Goggles and gloves on</p>"
        length.tolerance_max = 10.5
        self.env["pan.quality.point"].with_user(self.engineer).create(
            {
                "title": "Photo",
                "operation_id": change.new_bom_id.operation_ids[1].id,
                "test_type": "picture",
            }
        )
        self.assertEqual(
            {(x.action, x.name, x.old_value, x.new_value) for x in change.line_ids},
            {
                ("update", "Read", "Goggles on", "Goggles and gloves on"),
                ("update", "Length", "11", "10.5"),
                ("add", "Photo", "", ""),
            },
        )
        self.assertEqual(self.length.tolerance_max, 11, "the current one is as it was")

    def test_questions_in_what_changed(self):
        questions = [(0, 0, {"name": "Clean"}), (0, 0, {"name": "Dry"})]
        template = self._template(questions)
        self.read.write({"test_type": "worksheet", "template_id": template.id})
        self._role(self.review, self.approver)
        change = self._change()
        self.assertFalse(change.line_ids, "a copy has the same questions")
        change.stage_id = self.review
        self._answer(change, self.approver)
        read = self._steps(change)[0]
        shared = read.template_id.with_user(self.engineer)
        with self.assertRaises(AccessError):
            shared.question_ids[1].name = "Wet"
        with self.assertRaises(AccessError):
            shared.name = "Wet"
        read.with_user(self.engineer).template_id = shared.copy()
        self.assertFalse(change.line_ids, "a copy asks the same")
        read.template_id.question_ids[1].with_user(self.engineer).write(
            {"answer_type": "measure", "minimum": 1, "maximum": 2, "unit": "%"}
        )
        rows = change.line_ids.mapped(
            lambda x: (x.field_name, x.old_value, x.new_value)
        )
        self.assertEqual(rows, [("questions", "Clean, Dry", "Clean, Dry (1 to 2 %)")])
        self.assertEqual(change.approval_ids.state, "outdated")
        self.assertEqual(self.read.question_ids[1].answer_type, "pass_fail")
        with self.assertRaises(AccessError):
            self.read.question_ids[1].with_user(self.engineer).name = "Wet"

    def test_questions_of_the_current_version(self):
        """What changed in the current version meanwhile comes into the new one."""
        questions = [(0, 0, {"name": "Clean"})]
        template = self._template(questions)
        self.read.write({"test_type": "worksheet", "template_id": template.id})
        change = self._change()
        read = self._steps(change)[0]
        read.template_id = template.copy()
        self.read.question_ids.name = "Very clean"
        self.assertEqual(read.question_ids.mapped("name"), ["Clean"])
        change._take_theirs(
            {("step", "x"): self.read},
            {("step", "x"): read},
            [("step", "x", "questions")],
        )
        self.assertEqual(read.question_ids.mapped("name"), ["Very clean"])
        self.assertEqual(self.read.question_ids.mapped("name"), ["Very clean"])

    def _update(self, change, *theirs):
        """In the dialog: the current version for these fields, this change for the rest."""
        wizard = self.env["pan.plm.update.wizard"].browse(
            change.action_up_to_date()["res_id"]
        )
        for line in wizard.line_ids:
            line.use = "theirs" if line.field_name in theirs else "mine"
        wizard.with_user(self.engineer).action_confirm()

    def test_a_step_that_became_a_worksheet(self):
        """The type is refused without the questions: they are taken over together, whatever is chosen first."""
        template = self._template([(0, 0, {"name": "Clean"})])
        for theirs in (("questions", "test_type"), ("test_type",)):
            self.read.write({"test_type": "instructions", "template_id": False})
            change = self._change()
            self.read.write({"test_type": "worksheet", "template_id": template.id})
            self._update(change, *theirs)
            read = self._steps(change)[0]
            self.assertEqual(read.test_type, "worksheet")
            self.assertEqual(read.question_ids.mapped("name"), ["Clean"])
            self.assertFalse(change.line_ids or change.has_conflict)
            # And back.
            self.read.write({"test_type": "instructions", "template_id": False})
            self._update(change, *theirs)
            self.assertEqual(read.test_type, "instructions")
            self.assertFalse(read.template_id or change.line_ids)
            change.action_cancel()

    def test_limits_are_taken_over_together(self):
        self.length.write({"test_type": "measure", "tolerance_min": 1})
        self.length.tolerance_max = 2
        change = self._change()
        self.length.write({"tolerance_min": 11, "tolerance_max": 12})
        self._update(change, "tolerance_min", "tolerance_max")
        length = self._steps(change)[1]
        self.assertEqual((length.tolerance_min, length.tolerance_max), (11, 12))

    def test_worksheet_in_what_changed(self):
        self.read.write(
            {"worksheet_document": pdf("A"), "worksheet_document_name": "a"}
        )
        self._role(self.review, self.approver)
        change = self._change()
        read = self._steps(change)[0]
        self.assertEqual(read.worksheet_document_name, "a")
        self.assertFalse(change.line_ids, "the copy is the same file")
        change.stage_id = self.review
        self._answer(change, self.approver)
        read.write({"worksheet_document": pdf("B"), "worksheet_document_name": "b"})
        rows = change.line_ids.mapped(
            lambda x: (x.field_name, x.old_value, x.new_value)
        )
        self.assertEqual(rows, [("worksheet_document", "a", "b")])
        self.assertLess(len(str(change.base)), 20000, "which file, not the file")
        self.assertEqual(change.approval_ids.state, "outdated")

    def test_worksheet_of_the_current_version(self):
        change = self._change()
        self.read.write(
            {"worksheet_document": pdf("C"), "worksheet_document_name": "c"}
        )
        self.assertEqual(change.conflict_line_ids.mapped("new_value"), ["c"])
        self.env["pan.plm.update.wizard"].browse(
            change.action_up_to_date()["res_id"]
        ).action_theirs()
        read = self._steps(change)[0]
        self.assertEqual(read.worksheet_document, self.read.worksheet_document)
        self.assertEqual(read.worksheet_document_name, "c")

    def test_approval_is_for_the_steps_too(self):
        self._role(self.review, self.approver)
        change = self._change()
        change.stage_id = self.review
        self._answer(change, self.approver)
        self.assertEqual(change.approval_ids.state, "approved")
        self._steps(change)[1].tolerance_max = 99
        self.assertEqual(change.approval_ids.state, "outdated")

    def test_approval_is_for_what_a_step_is_about(self):
        """A step that is for other products only, or asked per piece, is not the step that was approved."""
        self._role(self.review, self.approver)
        change = self._change()
        change.stage_id = self.review
        category = self.env["product.category"].create({"name": "Other"})
        for vals in (
            {"product_ids": self.table.ids},
            {"product_category_ids": category.ids},
            {"measure_on": "operation"},
        ):
            self._answer(change, self.approver)
            self.assertEqual(change.approval_ids.state, "approved")
            self._steps(change)[1].write(vals)
            self.assertEqual(change.approval_ids.state, "outdated", vals)

    def test_current_steps_changed(self):
        change = self._change()
        self.length.tolerance_max = 12
        self.assertEqual(change.conflict_line_ids.mapped("new_value"), ["12"])
        action = change.action_up_to_date()
        wizard = self.env["pan.plm.update.wizard"].browse(action["res_id"])
        wizard.action_mine()
        self.assertFalse(change.has_conflict)
        self.assertEqual(
            change.line_ids.mapped(lambda x: (x.old_value, x.new_value)), [("12", "11")]
        )

    def test_new_orders_get_the_new_steps(self):
        change = self._change()
        self._steps(change)[1].tolerance_max = 10.5
        change.stage_id = self.ready
        change.action_apply()
        order = self.env["mrp.production"].create({"product_id": self.table.id})
        order.action_confirm()
        self.assertEqual(order.pan_check_ids.mapped("title"), ["Read", "Length"])
        self.assertEqual(order.pan_check_ids[1].tolerance_max, 10.5)

    def test_engineer_writes_only_the_new_steps(self):
        change = self._change()
        with self.assertRaises(AccessError):
            self.length.with_user(self.engineer).tolerance_max = 99
        with self.assertRaises(AccessError):
            self._steps(change)[1].operation_id = self.cut

    def test_a_step_of_a_colleague(self):
        change = self._change()
        self.length.tolerance_max = 12
        self.env["pan.quality.point"].create(
            {
                "title": "Photo",
                "operation_id": self.cut.id,
                "test_type": "picture",
            }
        )
        action = change.action_up_to_date()
        wizard = self.env["pan.plm.update.wizard"].with_user(self.engineer)
        wizard = wizard.browse(action["res_id"])
        self.assertEqual(set(wizard.line_ids.mapped("name")), {"Length", "Photo"})
        wizard.action_theirs()
        self.assertFalse(change.has_conflict)
        self.assertFalse(change.line_ids, "the same as the current version")
        steps = self._steps(change)
        self.assertEqual(steps.mapped("title"), ["Read", "Length", "Photo"])
        self.assertEqual(steps.operation_id.bom_id, change.new_bom_id)

    def test_a_step_of_an_operation_that_is_gone(self):
        """This change took the operation out: a step of a colleague has no place in it, and none on every order."""
        change = self._change()
        new = change.new_bom_id
        drill = self.bom.operation_ids[1]
        cut, archived = new.operation_ids
        cut.with_user(self.engineer).unlink()
        archived.with_user(self.engineer).active = False
        points = self.env["pan.quality.point"].with_context(active_test=False)
        points.create(
            [
                {
                    "title": f"Photo {operation.name}",
                    "operation_id": operation.id,
                    "test_type": "picture",
                }
                for operation in (self.cut, drill)
            ]
        )
        self.length.tolerance_max = 12
        before = points.search([])
        wizard = self.env["pan.plm.update.wizard"].browse(
            change.action_up_to_date()["res_id"]
        )
        self.assertEqual(
            set(wizard.line_ids.mapped("name")), {"Photo Cut", "Photo Drill", "Length"}
        )
        wizard.with_user(self.engineer).action_theirs()
        self.assertEqual(points.search([]), before, "no step without an operation")
        self.assertFalse(change.has_conflict)
        self.assertLessEqual(
            {("step", "remove", "Photo Cut", ""), ("step", "remove", "Length", "")},
            self._rows(change.line_ids),
        )
        said = str(change.message_ids[:3].mapped("body"))
        self.assertIn("Photo Cut", said)
        self.assertIn("Photo Drill", said)

    def test_an_operation_of_a_colleague_that_was_archived_here(self):
        change = self._change()
        new = change.new_bom_id
        new.operation_ids[1].with_user(self.engineer).active = False
        drill = self.bom.operation_ids[1]
        drill.time_cycle_manual = 20
        photo = {"title": "Photo", "operation_id": drill.id, "test_type": "picture"}
        self.env["pan.quality.point"].create(photo)
        wizard = self.env["pan.plm.update.wizard"].browse(
            change.action_up_to_date()["res_id"]
        )
        wizard.with_user(self.engineer).action_theirs()
        self.assertEqual(self._rows(change.line_ids), set())
        self.assertFalse(change.has_conflict)
        self.assertEqual(new.operation_ids.mapped("name"), ["Cut", "Drill"])
        self.assertEqual(new.operation_ids[1].pan_point_ids.title, "Photo")

    def test_an_operation_a_colleague_took_out(self):
        """Its steps went with it, here and there."""
        change = self._change()
        self.cut.unlink()
        self._update(change)
        self.assertEqual(
            change.new_bom_id.operation_ids.mapped("name"), ["Cut", "Drill"]
        )
        self.assertEqual(self._steps(change).mapped("title"), ["Read", "Length"])
        self.bom.operation_ids.unlink()
        wizard = self.env["pan.plm.update.wizard"].browse(
            change.action_up_to_date()["res_id"]
        )
        wizard.with_user(self.engineer).action_theirs()
        self.assertFalse(change.has_conflict)

    def _orders_and_a_new_version(self, count):
        orders = self.env["mrp.production"]
        for _number in range(count):
            orders |= orders.create({"product_id": self.table.id, "product_qty": 2})
        orders.action_confirm()
        change = self._change()
        steps = self._steps(change)
        steps[0].active = False
        steps[1].tolerance_max = 10.5
        change.stage_id = self.ready
        change.action_apply()
        return orders, change

    def test_an_order_to_the_new_version(self):
        order, change = self._orders_and_a_new_version(1)
        self.assertEqual(order.pan_check_ids.mapped("title"), ["Read", "Length"])
        order.action_pan_new_version()
        self.assertEqual(order.bom_id, change.new_bom_id)
        self.assertEqual(order.pan_check_ids.mapped("title"), ["Length"])
        self.assertEqual(order.pan_check_ids.tolerance_max, 10.5)
        self.assertEqual(order.pan_check_ids.workorder_id, order.workorder_ids[0])

    def test_an_order_with_an_answer_stays(self):
        order, _change = self._orders_and_a_new_version(1)
        order.pan_check_ids[0].action_pass()
        self.assertFalse(order.pan_new_bom_id)
        with self.assertRaises(UserError):
            order.action_pan_new_version()
        self.assertEqual(order.bom_id, self.bom)

    def test_back_to_the_old_steps(self):
        _order, _change = self._orders_and_a_new_version(1)
        action = self.bom.with_user(self.engineer).action_pan_restore()
        change = self.env["pan.plm.change"].browse(action["res_id"])
        self.assertEqual(
            self._rows(change.line_ids),
            {
                ("step", "add", "Read", ""),
                ("step", "update", "Length", "tolerance_max"),
            },
        )

    def test_a_step_does_not_hide_another(self):
        change = self._change()
        length = self._steps(change)[1]
        vals = {"title": "Hidden", "operation_id": length.operation_id.id}
        with self.assertRaises(UserError):
            length.pan_origin_ref = 0
        copied = length.with_context(pan_plm_new_version=True).copy(vals)
        self.assertFalse(copied.pan_origin_ref)
        copied.sudo().pan_origin_ref = length.pan_origin_ref
        change.sudo().base = change.base
        self.assertEqual(
            change.line_ids.mapped(lambda x: (x.kind, x.action, x.name)),
            [("step", "add", "Hidden")],
        )

    def test_who_looks_after_a_step(self):
        team = self.env["pan.quality.team"].create({"name": "Night"})
        change = self._change()
        self.length.team_id = team
        self.assertEqual(change.conflict_line_ids.field_name, "team_id")
        self._steps(change)[0].reason = "<p>Asked by a customer</p>"
        self.assertEqual(change.line_ids.mapped("field_name"), ["reason"])

    def test_a_step_that_says_it_is_another(self):
        change = self._change()
        read = self._steps(change)[0]
        step = read.create(
            {
                "title": "Hidden",
                "operation_id": read.operation_id.id,
                "test_type": "instructions",
                "pan_origin_ref": read.pan_origin_ref,
            }
        )
        self.assertFalse(step.pan_origin_ref)
        self.assertEqual(change.line_ids.mapped("name"), ["Hidden"])

    def test_steps_of_a_kit(self):
        """The work order of a kit in the order keeps its steps, once."""
        frame = self.env["product.product"].create({"name": "Frame"})
        kit = self.env["mrp.bom"].create(
            {
                "product_tmpl_id": frame.product_tmpl_id.id,
                "type": "phantom",
                "bom_line_ids": [(0, 0, {"product_id": self.glue.id})],
                "operation_ids": [
                    (0, 0, {"name": "Weld", "workcenter_id": self.saw.id})
                ],
            }
        )
        self.bom.bom_line_ids = [(0, 0, {"product_id": frame.id})]
        self.env["pan.quality.point"].create(
            {
                "title": "Seam",
                "operation_id": kit.operation_ids.id,
                "test_type": "pass_fail",
            }
        )
        order, _change = self._orders_and_a_new_version(1)
        titles = ["Length", "Seam"]
        self.assertIn("Seam", order.pan_check_ids.mapped("title"))
        order.action_pan_new_version()
        self.assertEqual(sorted(order.pan_check_ids.mapped("title")), titles)
        seam = order.pan_check_ids.filtered(lambda c: c.title == "Seam")
        self.assertEqual(seam.workorder_id.name, "Weld")
