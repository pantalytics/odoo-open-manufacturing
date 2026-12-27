# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .common import PlmCommon


@tagged("post_install", "-at_install")
class TestRestore(PlmCommon):
    def _applied(self, bom, edit):
        change = self._change(bom_id=bom.id)
        edit(change.new_bom_id)
        change.stage_id = self.ready
        change.action_apply()
        return change.new_bom_id

    def _versions(self):
        """Three: more wood in the second, glue for screws in the third."""

        def more_wood(new):
            self._line(new, self.wood).product_qty = 5

        def glue(new):
            self._line(new, self.screw).unlink()
            new.write(
                {
                    "bom_line_ids": [
                        (0, 0, {"product_id": self.glue.id, "product_qty": 1})
                    ]
                }
            )
            new.operation_ids[0].time_cycle_manual = 7

        second = self._applied(self.bom, more_wood)
        return self.bom, second, self._applied(second, glue)

    def _restore(self, bom):
        action = bom.with_user(self.engineer).action_pan_restore()
        return self.env["pan.plm.change"].browse(action["res_id"])

    def _content(self, bom):
        return (
            sorted(
                bom.bom_line_ids.mapped(lambda x: (x.product_id.name, x.product_qty))
            ),
            bom.operation_ids.mapped(lambda o: (o.name, o.time_cycle_manual)),
        )

    def test_back_to_the_first(self):
        first, _second, third = self._versions()
        change = self._restore(first)
        self.assertEqual((change.state, change.bom_id), ("progress", third))
        self.assertEqual(change.source_bom_id, first)
        self.assertTrue(third.active, "production goes on")
        self.assertEqual(self._content(change.new_bom_id), self._content(first))
        # Compared with the current version, part by part.
        self.assertEqual(
            self._rows(change.line_ids),
            {
                ("component", "update", "Wood", "product_qty"),
                ("component", "remove", "Glue", ""),
                ("component", "add", "Screw", ""),
                ("operation", "update", "Cut", "time_cycle_manual"),
            },
        )
        self.assertFalse(change.has_conflict)
        stages = change._stages()
        change.sudo().stage_id = stages.filtered("allow_apply")[:1]
        change.with_user(self.engineer).action_apply()
        new = change.new_bom_id
        self.assertEqual((new.active, new.pan_version), (True, 4))
        self.assertEqual(self._content(new), self._content(first))
        self.assertFalse(first.active or third.active)

    def test_conflict_as_always(self):
        first, _second, third = self._versions()
        change = self._restore(first)
        self._line(third.sudo(), self.wood).product_qty = 6
        self.assertEqual(
            self._rows(change.conflict_line_ids),
            {("component", "update", "Wood", "product_qty")},
        )
        wizard = self.env["pan.plm.update.wizard"].browse(
            change.with_user(self.engineer).action_up_to_date()["res_id"]
        )
        wizard.with_user(self.engineer).action_theirs()
        self.assertEqual(self._line(change.new_bom_id, self.wood).product_qty, 6)

    def test_files_come_back(self):
        Document = self.env["product.document"]
        file = Document.create(
            {
                "name": "drawing.pdf",
                "raw": b"one",
                "res_model": "product.template",
                "res_id": self.table.product_tmpl_id.id,
                "attached_on_mrp": "bom",
            }
        )

        def edit(new):
            new.pan_change_id.document_ids.raw = b"two"

        self._applied(self.bom, edit)
        self.assertEqual(file.raw, b"two")
        change = self._restore(self.bom)
        self.assertEqual(change.document_ids.raw, b"one")
        self.assertEqual(
            self._rows(change.line_ids),
            {("document", "update", "drawing.pdf", "checksum")},
        )

    def test_only_a_replaced_version(self):
        with self.assertRaises(UserError):
            self._restore(self.bom)
        change = self._change()
        with self.assertRaises(UserError):
            self._restore(change.new_bom_id)
        first, second, _third = self._versions()
        self.assertTrue(first.pan_is_replaced and second.pan_is_replaced)
        with self.assertRaises(AccessError):
            first.with_user(self.operator).action_pan_restore()
