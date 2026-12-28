# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .concurrent import ConcurrentCase


@tagged("post_install", "-at_install")
class TestConcurrent(ConcurrentCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(self.clean)
        with self.transaction() as env:
            table, wood = env["product.product"].create(
                [{"name": f"{self.name} {n}"} for n in range(2)]
            )
            kind = env["pan.plm.type"].create({"name": self.name})
            stage = env["pan.plm.stage"].create(
                {
                    "name": self.name,
                    "sequence": -100,
                    "allow_apply": True,
                    "type_ids": [(6, 0, kind.ids)],
                }
            )
            bom = env["mrp.bom"].create(
                {
                    "product_tmpl_id": table.product_tmpl_id.id,
                    "bom_line_ids": [(0, 0, {"product_id": wood.id, "product_qty": 1})],
                }
            )
            changes = env["pan.plm.change"].create(
                [
                    {
                        "name": self.name,
                        "type_id": kind.id,
                        "stage_id": stage.id,
                        "product_tmpl_id": bom.product_tmpl_id.id,
                        "bom_id": bom.id,
                    }
                ]
                * 2
            )
            for change in changes:
                change.action_start()
            self.kind, self.stage, self.bom = kind.id, stage.id, bom.id
            self.changes, self.products = list(changes.ids), (table | wood).ids
            self.boms = [bom.id]

    def clean(self):
        with self.transaction() as env:
            changes = env["pan.plm.change"].browse(self.changes)
            boms = env["mrp.bom"].browse(self.boms) | changes.new_bom_id
            changes.state = "draft"
            env.flush_all()
            env.cr.execute(
                "UPDATE pan_plm_change SET new_bom_id = NULL WHERE id IN %s",
                [tuple(self.changes)],
            )
            env.invalidate_all()
            changes.unlink()
            boms.unlink()
            env["pan.plm.stage"].browse(self.stage).unlink()
            env["pan.plm.type"].browse(self.kind).unlink()
            env["product.product"].browse(self.products).product_tmpl_id.unlink()

    @mute_logger("odoo.sql_db", "odoo.service.model")
    def test_two_applied_at_once(self):
        def apply(which):
            return lambda env: (
                env["pan.plm.change"].browse(self.changes[which]).action_apply()
            )

        results = self.together(apply(0), apply(1))
        failed = [r for r in results if isinstance(r, Exception)]
        self.assertEqual([type(r) for r in failed], [UserError])
        with self.transaction() as env:
            table = env["product.product"].browse(self.products[0])
            self.assertEqual(len(table.bom_ids), 1)
            states = env["pan.plm.change"].browse(self.changes).mapped("state")
            self.assertEqual(sorted(states), ["done", "progress"])

    @mute_logger("odoo.sql_db", "odoo.service.model")
    def test_changed_while_it_is_approved(self):
        """Whoever comes first: what was approved is what was seen."""
        with self.transaction() as env:
            role = env["pan.plm.role"].create(
                {"name": "x", "stage_id": self.stage, "user_ids": [(6, 0, [1])]}
            )
            change = env["pan.plm.change"].browse(self.changes[0])
            change._enter_stage()
            seen, line, role = (
                change.fingerprint,
                change.new_bom_id.bom_line_ids.id,
                role.id,
            )

        def approve(env):
            change = env["pan.plm.change"].browse(self.changes[0])
            change.with_context(pan_seen=seen).action_approve()

        def edit(env):
            env["mrp.bom.line"].browse(line).product_qty = 3

        self.together(approve, edit)
        with self.transaction() as env:
            change = env["pan.plm.change"].browse(self.changes[0])
            self.assertEqual(change.line_ids.new_value, "3")
            self.assertIn(change.approval_ids.state, ("outdated", "open"))
            with self.assertRaises(UserError):
                change.action_apply()

    @mute_logger("odoo.sql_db", "odoo.service.model")
    def test_colleague_changes_it_while_somebody_chooses(self):
        """The dialog says what is undone. What came in after that was not seen, so it is not undone either."""
        with self.transaction() as env:
            line = env["mrp.bom"].browse(self.bom).bom_line_ids.id
            change = env["pan.plm.change"].browse(self.changes[0])
            change.new_bom_id.bom_line_ids.product_qty = 7
            env["mrp.bom.line"].browse(line).product_qty = 2
            env.flush_all()
            env.invalidate_all()
            wizard = change.action_up_to_date()["res_id"]

        def mine(env):
            env["pan.plm.update.wizard"].browse(wizard).action_mine()

        def edit(env):
            env["mrp.bom.line"].browse(line).product_qty = 3

        self.together(mine, edit)
        with self.transaction() as env:
            change = env["pan.plm.change"].browse(self.changes[0])
            self.assertTrue(change.has_conflict, "whoever was first: it is asked again")
            with self.assertRaises(UserError):
                change.action_apply()

    @mute_logger("odoo.sql_db", "odoo.service.model")
    def test_two_files_at_once(self):
        """Two bills of materials of one product: each change has another version of another file of the product, and
        neither touches a row of the other."""
        with self.transaction() as env:
            bom = env["mrp.bom"].browse(self.bom)
            env["product.document"].create(
                [
                    {
                        "name": name,
                        "raw": b"x",
                        "res_model": "product.template",
                        "res_id": bom.product_tmpl_id.id,
                        "attached_on_mrp": "bom",
                    }
                    for name in ("a", "b")
                ]
            )
            other = bom.copy()
            changes = env["pan.plm.change"].browse(self.changes)
            changes.action_cancel()
            pair = []
            for which, one in enumerate((bom, other)):
                change = changes[0].copy({"bom_id": one.id, "stage_id": self.stage})
                change.action_start()
                change.document_ids[which].raw = b"new"
                pair.append(change.id)
            self.changes += pair
            self.boms.append(other.id)

        def apply(which):
            return lambda env: env["pan.plm.change"].browse(pair[which]).action_apply()

        results = self.together(apply(0), apply(1))
        failed = [r for r in results if isinstance(r, Exception)]
        self.assertEqual([type(r) for r in failed], [UserError], results)

    @mute_logger("odoo.sql_db", "odoo.service.model")
    def test_file_attached_while_it_is_applied(self):
        """A file on the current bill of materials does not stay behind with the old version: the change is refused, or
        the file."""

        def apply(env):
            env["pan.plm.change"].browse(self.changes[0]).action_apply()

        def attach(env):
            attachment = env["ir.attachment"].create(
                {"name": "a", "raw": b"x", "res_model": "mrp.bom", "res_id": self.bom}
            )
            attachment._post_add_create()

        results = self.together(apply, attach)
        failed = [r for r in results if isinstance(r, Exception)]
        self.assertEqual(len(failed), 1, results)
        self.assertIsInstance(failed[0], UserError)
        with self.transaction() as env:
            old = env["mrp.bom"].browse(self.bom)
            count = env["product.document"].search_count(
                [("res_model", "=", "mrp.bom"), ("res_id", "=", self.bom)]
            )
            self.assertEqual(count, 1 if old.active else 0)
