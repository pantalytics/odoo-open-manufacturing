# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import json
from importlib import util

from odoo import http
from odoo.exceptions import AccessError, UserError
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tools import file_path

from .common import PlmCommon


@tagged("post_install", "-at_install")
class TestDocument(PlmCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.product = cls.table.product_tmpl_id
        cls.drawing = cls._file(cls.product, "drawing.pdf", b"one")
        cls.manual = cls._file(cls.product, "manual.pdf", b"read")

    @classmethod
    def _file(cls, record, name, raw, user=None, **vals):
        return (
            cls.env["product.document"]
            .with_user(user or cls.env.user)
            .create(
                {
                    "name": name,
                    "raw": raw,
                    "res_model": record._name,
                    "res_id": record.id,
                    "attached_on_mrp": "bom",
                    **vals,
                }
            )
        )

    def _of(self, change, name):
        return change.document_ids.filtered(lambda d: d.name == name)

    def _now(self, documents):
        return {d.name: d.raw for d in documents}

    def _product_files(self):
        found = self.env["product.document"].search(
            [("res_model", "=", "product.template"), ("res_id", "=", self.product.id)]
        )
        return self._now(found)

    def _apply(self, change):
        change.stage_id = self.ready
        change.action_apply()
        self.assertEqual(change.state, "done")

    def test_replaced_added_and_taken_out(self):
        order = self.env["mrp.production"].create(
            {"product_id": self.table.id, "product_qty": 1}
        )
        change = self._change()
        old = {"drawing.pdf": b"one", "manual.pdf": b"read"}
        self.assertEqual(self._now(change.document_ids), old)
        self.assertFalse(change.line_ids, "a copy is no change")
        self._of(change, "drawing.pdf").with_user(self.engineer).raw = b"three"
        self._of(change, "manual.pdf").with_user(self.engineer).unlink()
        self._file(change, "label.pdf", b"new", user=self.engineer)
        self.assertEqual(
            self._rows(change.line_ids),
            {
                ("document", "update", "drawing.pdf", "checksum"),
                ("document", "remove", "manual.pdf", ""),
                ("document", "add", "label.pdf", ""),
            },
        )
        line = change.line_ids.filtered("field_name")
        self.assertEqual(line.field_label, "File")
        self.assertEqual(self._product_files(), old, "production goes on")
        self.assertEqual(
            self._now(change.new_bom_id._pan_documents()),
            self._now(change.document_ids),
        )
        self._apply(change)
        new = {"drawing.pdf": b"three", "label.pdf": b"new"}
        self.assertEqual(self._product_files(), new)
        self.assertEqual(self._now(change.document_ids), new)
        self.assertEqual(self._now(change.new_bom_id._pan_documents()), new)
        self.assertFalse(self.manual.active)
        # What was made with the old version was made with the old files.
        self.assertEqual(order.bom_id, self.bom)
        shown = order.action_pan_documents()["domain"]
        shown = self.env["product.document"].search(shown)
        self.assertEqual(self._now(shown), old)
        self.assertEqual(order.pan_document_count, 2)
        self.assertEqual(self._now(self.bom._get_extra_attachments()), old)
        # Whatever happens to the files of the product after it.
        self.drawing.raw = b"by hand"
        self.assertEqual(self._now(self.bom._pan_documents()), old)
        self.assertEqual(self._now(change.document_ids), new)

    def test_part_of_the_approval(self):
        self._role(self.new, self.approver)
        change = self._change()
        self._answer(change, self.approver)
        self.assertTrue(change.is_approved)
        self._of(change, "drawing.pdf").raw = b"two"
        self.assertFalse(change.is_approved)
        self.assertEqual(change.activity_ids.user_id, self.approver)
        self._answer(change, self.approver)
        self._file(change, "label.pdf", b"new")
        self.assertFalse(change.is_approved)
        self._answer(change, self.approver)
        # From the messages, without the document.
        self._of(change, "label.pdf").ir_attachment_id.unlink()
        self.assertFalse(change.is_approved)
        self.assertFalse(change.line_ids.filtered(lambda x: x.name == "label.pdf"))

    def test_changed_meanwhile(self):
        """The file of a colleague is not undone in silence."""
        mine, theirs = self._change(), self._change(name="Theirs")
        self._of(mine, "manual.pdf").raw = b"mine"
        self._of(theirs, "drawing.pdf").raw = b"theirs"
        self._file(theirs, "label.pdf", b"label")
        self._apply(theirs)
        self.assertTrue(mine.has_conflict)
        self.assertEqual(
            {r for r in self._rows(mine.conflict_line_ids) if r[0] == "document"},
            {
                ("document", "update", "drawing.pdf", "checksum"),
                ("document", "add", "label.pdf", ""),
            },
        )
        mine.stage_id = self.ready
        with self.assertRaises(UserError):
            mine.action_apply()
        action = mine.action_up_to_date()
        wizard = self.env[action["res_model"]].browse(action["res_id"])
        wizard.with_user(self.engineer).action_theirs()
        self.assertFalse(mine.has_conflict)
        self.assertEqual(
            self._rows(mine.line_ids),
            {("document", "update", "manual.pdf", "checksum")},
        )
        mine.action_apply()
        self.assertEqual(
            self._product_files(),
            {"drawing.pdf": b"theirs", "manual.pdf": b"mine", "label.pdf": b"label"},
        )

    def test_product_changed_by_hand(self):
        change = self._change()
        self.manual.active = False
        self.assertEqual(
            self._rows(change.conflict_line_ids),
            {("document", "remove", "manual.pdf", "")},
        )

    def test_product_only(self):
        change = self._change(apply_on="product", bom_id=False)
        self._of(change, "drawing.pdf").raw = b"two"
        self.assertEqual(
            self._rows(change.line_ids),
            {("document", "update", "drawing.pdf", "checksum")},
        )
        self.drawing.raw = b"by hand"
        self.assertTrue(change.has_conflict)
        change.stage_id = self.ready
        with self.assertRaises(UserError):
            change.action_apply()
        action = change.action_up_to_date()
        wizard = self.env[action["res_model"]].browse(action["res_id"])
        wizard.with_user(self.engineer).action_mine()
        change.action_apply()
        self.assertEqual(self._product_files()["drawing.pdf"], b"two")
        self.assertEqual(self.product.pan_version, 2)
        old = self.env["product.document"].search(
            [("res_id", "=", self.product.id), ("active", "=", False)]
        )
        self.assertEqual(self._now(old), {"drawing.pdf": b"by hand"})

    def test_hidden_files_and_other_companies_stay_out(self):
        company = self.env["res.company"].create({"name": "Other"})
        self._file(self.product, "offer.pdf", b"x", attached_on_mrp="hidden")
        self._file(self.product, "theirs.pdf", b"x", company_id=company.id)
        change = self._change()
        self.assertNotIn("offer.pdf", change.document_ids.mapped("name"))
        self.assertNotIn("theirs.pdf", change.document_ids.mapped("name"))

    def test_who_may(self):
        change = self._change()
        Document = self.env["product.document"]
        with self.assertRaises(AccessError):
            self._file(self.product, "x.pdf", b"x", user=self.engineer)
        with self.assertRaises(AccessError):
            self.drawing.with_user(self.engineer).raw = b"x"
        with self.assertRaises(AccessError):
            self._of(change, "drawing.pdf").with_user(self.operator).raw = b"x"
        self.assertEqual(
            self._of(change, "drawing.pdf").with_user(self.operator).raw, b"one"
        )
        with self.assertRaises(UserError):
            self._of(change, "drawing.pdf").with_user(self.engineer).write(
                {"res_model": "product.template", "res_id": self.product.id}
            )
        # Who manages the documents of products keeps that, also as an engineer.
        both = new_test_user(
            self.env,
            "plm-both",
            groups="pan_plm.group_user,product.group_product_manager",
        )
        self._file(self.product, "x.pdf", b"x", user=both).unlink()
        file = self._of(change, "drawing.pdf")
        change.action_cancel()
        for act in (
            lambda user: file.with_user(user).write({"raw": b"x"}),
            lambda user: file.ir_attachment_id.with_user(user).write({"raw": b"x"}),
            lambda user: file.ir_attachment_id.with_user(user).unlink(),
            lambda user: self._file(change, "x.pdf", b"x", user=user),
        ):
            for user in (self.engineer, both):
                with self.assertRaises(UserError):
                    act(user)
        change.action_reopen()
        file.with_user(self.engineer).raw = b"two"
        self._apply(change)
        old = Document.search(
            [("res_model", "=", "mrp.bom"), ("res_id", "=", self.bom.id)]
        )
        with self.assertRaises(UserError):
            old[0].with_user(both).raw = b"x"

    def test_file_on_the_new_version(self):
        """Added at the messages of the new version, it is no file of the product yet."""
        change = self._change()
        attachment = self.env["ir.attachment"].create(
            {
                "name": "label.pdf",
                "raw": b"new",
                "res_model": "mrp.bom",
                "res_id": change.new_bom_id.id,
            }
        )
        attachment._post_add_create()
        self.assertNotIn("label.pdf", self._product_files())
        self.assertIn("label.pdf", change.document_ids.mapped("name"))

    def test_migration(self):
        """A change that was open before files counted: it gets them, and keeps its approval."""
        self._role(self.new, self.approver)
        change = self._change()
        self._answer(change, self.approver)
        change.sudo().document_ids.unlink()
        change.sudo().base = {k: v for k, v in change.base.items() if k != "document"}
        change.sudo().approval_ids.fingerprint = change.fingerprint
        path = file_path("pan_plm/migrations/19.0.1.2.0/post-migration.py")
        spec = util.spec_from_file_location("plm_migration", path)
        module = util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.env.flush_all()
        module.migrate(self.env.cr, "19.0.1.1.0")
        self.env.invalidate_all()
        self.assertEqual(len(change.document_ids), 2)
        self.assertFalse(change.line_ids or change.has_conflict)
        self.assertTrue(change.is_approved)


@tagged("post_install", "-at_install")
class TestUpload(HttpCase, PlmCommon):
    def test_upload(self):
        change = self._change()
        self.authenticate("plm-engineer", "plm-engineer")
        answer = self.url_open(
            "/product/document/upload",
            data={
                "csrf_token": http.Request.csrf_token(self),
                "res_model": change._name,
                "res_id": change.id,
            },
            files={"ufile": ("label.pdf", b"new", "application/pdf")},
        )
        self.assertIn("success", json.loads(answer.text))
        self.assertEqual(change.document_ids.mapped("name"), ["label.pdf"])
        self.assertEqual(change.document_ids.create_uid, self.engineer)
