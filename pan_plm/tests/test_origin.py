# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import DocumentCommon


@tagged("post_install", "-at_install")
class TestOrigin(DocumentCommon):
    """Nobody can make a part look like the copy of another one, and so hide it from who approves."""

    def _hidden(self, change):
        """A part of each kind of the new version, as the engineer who made it."""
        new = change.new_bom_id.with_user(self.engineer)
        return (
            (self._line(new, self.wood), {"product_qty": 99, "bom_id": new.id}),
            (new.operation_ids[0], {"name": "Hidden", "bom_id": new.id}),
            (new.byproduct_ids, {"product_qty": 3, "bom_id": new.id}),
        )

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.bom.byproduct_ids = [(0, 0, {"product_id": cls.glue.id, "product_qty": 1})]

    def test_refused(self):
        change = self._change()
        for part, vals in self._hidden(change):
            origin = part.pan_origin_ref
            self.assertTrue(origin)
            with self.assertRaises(UserError):
                part.write({"pan_origin_ref": 0})
            made = part.copy({**vals, "pan_origin_ref": origin})
            self.assertFalse(made.pan_origin_ref)
            data = part.copy_data(vals)[0]
            made = part.create({**data, "pan_origin_ref": origin})
            self.assertFalse(made.pan_origin_ref)
            made = part.with_context(default_pan_origin_ref=origin).create(data)
            self.assertFalse(made.pan_origin_ref)
            made = part.with_context(pan_plm_new_version=True).copy(vals)
            self.assertFalse(made.pan_origin_ref)
        file = self._of(change, "drawing.pdf").with_user(self.engineer)
        for vals in ({"pan_origin_ref": 1}, {"pan_of_product": False}):
            with self.assertRaises(UserError):
                file.write(vals)
        vals = {
            "name": "x",
            "raw": b"x",
            "res_model": change._name,
            "res_id": change.id,
        }
        made = file.create({**vals, "pan_origin_ref": 1, "pan_of_product": True})
        self.assertFalse(made.pan_origin_ref or made.pan_of_product)
        made = file.with_context(
            default_pan_origin_ref=1, default_pan_of_product=True
        ).create(
            {"name": "x", "raw": b"x", "res_model": change._name, "res_id": change.id}
        )
        self.assertFalse(made.pan_origin_ref or made.pan_of_product)

    def test_two_copies_are_two_parts(self):
        """Also when it is there already, whoever wrote it."""
        change = self._change()
        for part, vals in self._hidden(change):
            part.sudo().copy({**vals, "pan_origin_ref": part.pan_origin_ref})
        file = self._of(change, "drawing.pdf").sudo()
        file.copy({"name": "hidden.pdf", "pan_origin_ref": file.pan_origin_ref})
        change.sudo().base = change.base
        self.assertEqual(
            {(x.kind, x.action) for x in change.line_ids},
            {
                ("component", "add"),
                ("operation", "add"),
                ("byproduct", "add"),
                ("document", "add"),
            },
        )
        self._apply(change)
        self.assertEqual(self._bom_files(change.new_bom_id), {"hidden.pdf": b"one"})

    def test_a_version_is_not_made_by_hand(self):
        change = self._change()
        bom = self.env["mrp.bom"].with_user(self.manager)
        made = bom.with_context(default_pan_change_id=change.id).create(
            {"product_tmpl_id": self.product.id, "pan_version": 7}
        )
        self.assertEqual((made.pan_version, made.pan_change_id.id), (1, False))


@tagged("post_install", "-at_install")
class TestFieldsOfOtherModules(DocumentCommon):
    def test_how_many_people(self):
        """With the cost of people on the shop floor an operation says how many it takes."""
        if "pan_employee_ratio" not in self.env["mrp.routing.workcenter"]._fields:
            return
        self._role(self.new, self.approver)
        change = self._change()
        self._answer(change, self.approver)
        change.new_bom_id.operation_ids[0].pan_employee_ratio = 3
        self.assertEqual(
            self._rows(change.line_ids),
            {("operation", "update", "Cut", "pan_employee_ratio")},
        )
        self.assertFalse(change.is_approved)
        self.bom.operation_ids[1].pan_employee_ratio = 2
        self.assertEqual(
            self._rows(change.conflict_line_ids),
            {("operation", "update", "Drill", "pan_employee_ratio")},
        )
