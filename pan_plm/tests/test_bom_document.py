# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import json
from datetime import timedelta

from odoo import fields, http
from odoo.exceptions import AccessError, UserError
from odoo.tests import HttpCase, JsonRpcException, new_test_user, tagged
from odoo.tools import mute_logger

from .common import DocumentCommon


@tagged("post_install", "-at_install")
class TestBomDocument(DocumentCommon):
    """Files of one bill of materials, not of the product."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.other = cls.bom.copy()
        cls.jig = cls._attach(cls.bom, "jig.pdf", b"jig")

    @classmethod
    def _attach(cls, record, name, raw, user=None):
        """As the button Attach Files does it."""
        attachment = (
            cls.env["ir.attachment"]
            .with_user(user or cls.env.user)
            .sudo()
            .create(
                {
                    "name": name,
                    "raw": raw,
                    "res_model": record._name,
                    "res_id": record.id,
                }
            )
        )
        attachment._post_add_create()
        return attachment._pan_documents()

    def _shown(self, bom, user=None):
        bom = bom.with_user(user or self.env.user)
        found = self.env["product.document"].with_user(user or self.env.user)
        found = found.search(bom.action_pan_plm_documents()["domain"])
        self.assertEqual(bom.pan_document_count, len(found))
        return self._now(found)

    def test_each_bill_has_its_own(self):
        self._attach(self.other, "jig.pdf", b"other")
        both = {"drawing.pdf": b"one", "manual.pdf": b"read"}
        self.assertEqual(self._product_files(), both)
        self.assertEqual(self._shown(self.bom), {**both, "jig.pdf": b"jig"})
        self.assertEqual(self._shown(self.other), {**both, "jig.pdf": b"other"})
        self.assertIn(
            self.jig.ir_attachment_id, self.bom._get_mail_thread_data_attachments()
        )
        self.assertNotIn(
            self.jig.ir_attachment_id, self.other._get_mail_thread_data_attachments()
        )
        change = self._change()
        self.assertEqual(self._now(change.document_ids)["jig.pdf"], b"jig")
        self.assertFalse(change.line_ids)
        self._of(change, "jig.pdf").with_user(self.engineer).raw = b"new"
        self._of(change, "drawing.pdf").raw = b"two"
        self.assertEqual(
            self._rows(change.line_ids),
            {
                ("document", "update", "jig.pdf", "checksum"),
                ("document", "update", "drawing.pdf", "checksum"),
            },
        )
        self._apply(change)
        self.assertEqual(self._shown(change.new_bom_id)["jig.pdf"], b"new")
        self.assertEqual(self._bom_files(change.new_bom_id), {"jig.pdf": b"new"})
        self.assertEqual(
            self._shown(self.bom),
            {**both, "jig.pdf": b"jig"},
            "the old version keeps what it was made with",
        )
        self.assertEqual(self._shown(self.other)["jig.pdf"], b"other")
        self.assertEqual(self._shown(self.other)["drawing.pdf"], b"two")

    def test_taken_out_and_back(self):
        change = self._change()
        self._of(change, "jig.pdf").with_user(self.engineer).unlink()
        self.assertEqual(
            self._rows(change.line_ids), {("document", "remove", "jig.pdf", "")}
        )
        self._apply(change)
        second = change.new_bom_id
        self.assertNotIn("jig.pdf", self._shown(second))
        self.assertIn("jig.pdf", self._shown(self.bom))
        back = self.env["pan.plm.change"].browse(
            self.bom.with_user(self.engineer).action_pan_restore()["res_id"]
        )
        self.assertEqual(
            self._rows(back.line_ids), {("document", "add", "jig.pdf", "")}
        )

    def test_back_over_two_versions(self):
        """The same file in every version is one file, however often it was copied."""
        for content in (b"two", b"three"):
            bom = self.bom._pan_now()
            change = self._change(bom_id=bom.id)
            self._of(change, "jig.pdf").raw = content
            self._apply(change)
        back = self.env["pan.plm.change"].browse(
            self.bom.with_user(self.engineer).action_pan_restore()["res_id"]
        )
        self.assertEqual(self._of(back, "jig.pdf").raw, b"jig")
        self.assertEqual(
            self._rows(back.line_ids),
            {("document", "update", "jig.pdf", "checksum")},
        )

    def test_conflict(self):
        mine, elsewhere = self._change(), self._change(bom_id=self.other.id)
        self._of(mine, "jig.pdf").raw = b"mine"
        self.jig.with_user(self.manager).raw = b"by hand"
        self._attach(self.bom, "gauge.pdf", b"gauge", self.manager)
        self.assertEqual(
            self._rows(mine.conflict_line_ids),
            {
                ("document", "update", "jig.pdf", "checksum"),
                ("document", "add", "gauge.pdf", ""),
            },
        )
        self.assertFalse(elsewhere.has_conflict, "of the other bill of materials")
        mine.stage_id = self.ready
        with self.assertRaises(UserError):
            mine.action_apply()
        wizard = mine.action_up_to_date()["res_id"]
        wizard = self.env["pan.plm.update.wizard"].browse(wizard)
        wizard.with_user(self.engineer).action_theirs()
        mine.action_apply()
        self.assertEqual(
            self._bom_files(mine.new_bom_id),
            {"jig.pdf": b"by hand", "gauge.pdf": b"gauge"},
        )

    def test_a_file_of_a_message_is_no_design_file(self):
        self.bom.message_post(body="Look", attachments=[("photo.png", b"photo")])
        self.assertIn("photo.png", self.bom.message_ids.attachment_ids.mapped("name"))
        self.assertNotIn("photo.png", self._shown(self.bom))
        self.assertNotIn("photo.png", self._change().document_ids.mapped("name"))

    def test_who_may(self):
        with self.assertRaises(AccessError):
            self._attach(self.bom, "x.pdf", b"x", self.operator)
        with self.assertRaises(AccessError):
            self._attach(self.bom, "x.pdf", b"x", self.engineer)
        for write in (
            lambda: self.jig.with_user(self.engineer).write({"raw": b"x"}),
            lambda: self.jig.with_user(self.engineer).unlink(),
        ):
            with self.assertRaises(AccessError):
                write()
        # Who manages products, and reads nothing of Manufacturing.
        seller = new_test_user(
            self.env,
            "plm-products",
            groups="base.group_user,product.group_product_manager",
        )
        self.assertEqual(self.drawing.with_user(seller).name, "drawing.pdf")
        jig = self.jig.with_user(seller)
        change_file = self._of(self._change(), "jig.pdf").with_user(seller)
        for document in (jig, change_file):
            self.assertFalse(document.search([("id", "=", document.id)]))
            for act in (
                lambda d=document: d.read(["raw"]),
                lambda d=document: d.write({"active": False}),
                lambda d=document: d.unlink(),
            ):
                with self.assertRaises(AccessError):
                    act()
        self.assertEqual(self.jig.with_user(self.operator).raw, b"jig")

    def test_the_files_of_an_old_version_stay(self):
        change = self._change()
        self._apply(change)
        with self.assertRaises(UserError):
            self._attach(self.bom, "x.pdf", b"x", self.manager)
        self.assertNotIn("x.pdf", self._product_files())
        for act in (
            lambda: self.jig.with_user(self.manager).write({"raw": b"x"}),
            lambda: self.jig.ir_attachment_id.with_user(self.manager).unlink(),
        ):
            with self.assertRaises(UserError):
                act()

    def test_no_file_on_a_version_that_does_not_go_on(self):
        change = self._change()
        change.action_cancel()
        with self.assertRaises(UserError):
            self._attach(change.new_bom_id, "x.pdf", b"x", self.manager)
        self.assertNotIn("x.pdf", self._product_files())

    def test_two_companies(self):
        """A bill of materials for all companies: each sees its own files, and no version loses those of another one."""
        ours, theirs = self.env["res.company"].create([{"name": "A"}, {"name": "B"}])
        self.bom.operation_ids.unlink()
        self.bom.company_id = False
        (self.drawing | self.manual | self.jig).company_id = False
        user = new_test_user(
            self.env,
            "plm-b",
            groups="pan_plm.group_user",
            company_id=theirs.id,
            company_ids=[(6, 0, theirs.ids)],
        )
        reader = new_test_user(
            self.env,
            "plm-a",
            groups="mrp.group_mrp_user",
            company_id=ours.id,
            company_ids=[(6, 0, ours.ids)],
        )
        self._file(self.product, "ours.pdf", b"ours", company_id=ours.id)
        self._file(self.product, "theirs.pdf", b"theirs", company_id=theirs.id)
        self._file(self.bom, "ours-jig.pdf", b"jig", company_id=ours.id)
        change = self._change(user=user, company_id=theirs.id)
        names = set(change.document_ids.mapped("name"))
        self.assertEqual(names, {"drawing.pdf", "manual.pdf", "jig.pdf", "theirs.pdf"})
        self._apply(change)
        old = self.bom
        self.assertEqual(
            set(self._shown(old, reader)),
            {"drawing.pdf", "manual.pdf", "jig.pdf", "ours.pdf", "ours-jig.pdf"},
        )
        self.assertEqual(set(self._shown(old, user)), names)
        self.assertEqual(
            set(self._shown(change.new_bom_id, reader)),
            {"drawing.pdf", "manual.pdf", "jig.pdf", "ours.pdf", "ours-jig.pdf"},
        )
        self.assertEqual(set(self._shown(change.new_bom_id, user)), names)
        for document in self.env["product.document"].search(
            [("res_model", "=", "mrp.bom"), ("res_id", "=", old.id)]
        ):
            company = (
                ours if document.name.startswith("ours") else self.env["res.company"]
            )
            company = theirs if document.name == "theirs.pdf" else company
            self.assertEqual(document.company_id, company, document.name)

    def test_files_that_were_there_before(self):
        """Older versions of Odoo left them on the bill of materials."""
        loose, sent, shown = self.env["ir.attachment"].create(
            [
                {
                    "name": name,
                    "raw": name.encode(),
                    "res_model": "mrp.bom",
                    "res_id": self.bom.id,
                }
                for name in ("loose", "sent", "shown")
            ]
        )
        message = self.bom.message_post(body="x")
        message.attachment_ids = sent
        message.body = f'<img src="/web/image/{shown.id}?a=1"/>'
        adopted = self.env["product.document"]._pan_adopt()
        ours = adopted.filtered(lambda d: d.res_id == self.bom.id)
        self.assertEqual(ours.ir_attachment_id, loose)
        self.assertEqual(self._shown(self.bom)["loose"], b"loose")
        self.assertFalse(self.env["product.document"]._pan_adopt())

    def test_migration(self):
        """An open change of the version before this one keeps its approval; an applied one says who applied it."""
        self._role(self.new, self.approver)
        change = self._change()
        self._answer(change, self.approver)
        applied = self._change(bom_id=self.other.id)
        self._answer(applied, self.approver)
        applied.stage_id = self.ready
        self.env.flush_all()
        self.env.cr.precommit.run()
        applied.with_user(self.manager).sudo().with_context(
            pan_seen=applied.fingerprint
        ).action_apply()
        self.env.cr.precommit.run()
        applied.sudo().applied_user_id = False
        self._of(change, "jig.pdf").sudo().unlink()
        attachment = self.jig.ir_attachment_id
        self.env.flush_all()
        self.env.cr.execute("DELETE FROM product_document WHERE id = %s", [self.jig.id])
        self.env.invalidate_all()
        base = {**change.base, "document": dict(change.base["document"])}
        del base["document"][str(self.jig.id)]
        for one in base["operation"].values():
            del one["values"]["time_mode"]
        change.sudo().base = base
        change.sudo().approval_ids.fingerprint = change.fingerprint
        self.assertFalse(change.line_ids)
        self._migrate("19.0.1.2.0")
        self.assertTrue(attachment._pan_documents())
        self.assertEqual(self._now(change.document_ids)["jig.pdf"], b"jig")
        self.assertFalse(change.line_ids or change.has_conflict)
        self.assertTrue(change.is_approved)
        self.assertEqual(applied.applied_user_id, self.manager)

    def test_migration_again(self):
        """After an update that stopped halfway people went on: what they did stays, and a file that was removed earlier
        is no conflict."""
        self._role(self.new, self.approver)
        gone = self._file(self.product, "gone.pdf", b"gone")
        gone.active = False
        applied = self._change(bom_id=self.other.id)
        self._answer(applied, self.approver)
        self._apply(applied)
        applied.sudo().applied_user_id = self.approver
        change = self._change()
        self._answer(change, self.approver)
        change.sudo().has_conflict = True
        jig = self._of(change, "jig.pdf")
        self.assertTrue(jig.pan_origin_ref)
        self._migrate("19.0.1.3.0")
        self.assertFalse(jig.pan_of_product, "of the bill of materials")
        self.assertFalse(change.has_conflict or change.conflict_line_ids)
        self.assertTrue(change.is_approved)
        self.assertEqual(applied.applied_user_id, self.approver)

    def test_files_that_were_taken_out(self):
        """A screen that shows archived versions does not bring back archived files."""
        gone = self._file(self.product, "gone.pdf", b"gone")
        gone.active = False
        change = self._change()
        self._of(change, "manual.pdf").with_user(self.engineer).active = False
        count = change.document_count
        context = change.action_open_version()["context"]
        new = change.new_bom_id.with_user(self.engineer).with_context(**context)
        line = self._line(new, self.wood)
        new.web_save({"bom_line_ids": [(1, line.id, {"product_qty": 7})]}, {"id": {}})
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertFalse(change.conflict_line_ids or change.has_conflict)
        self.assertIn(
            ("document", "remove", "manual.pdf", ""), self._rows(change.line_ids)
        )
        shown = change.with_context(**context)
        self.assertEqual(shown.document_count, count)
        for bom in (self.bom, change.new_bom_id):
            self.assertEqual(
                bom.with_context(**context)._pan_documents().ids,
                bom._pan_documents().ids,
            )
        change.stage_id = self.ready
        shown.action_apply()
        self.assertNotIn("manual.pdf", self._product_files())
        self.assertNotIn("gone.pdf", self._bom_files(self.bom))


@tagged("post_install", "-at_install")
class TestChatter(HttpCase, DocumentCommon):
    def _upload(self, login, bom):
        self.authenticate(login, login)
        answer = self.url_open(
            "/mail/attachment/upload",
            data={
                "csrf_token": http.Request.csrf_token(self),
                "thread_model": "mrp.bom",
                "thread_id": bom.id,
            },
            files={"ufile": ("label.pdf", b"new", "application/pdf")},
        )
        return json.loads(answer.text) if answer.ok else {}

    def test_attach_files(self):
        """On the new version: in the change, and after it is applied an operator sees it."""
        change = self._change()
        self.assertIn("data", self._upload("plm-engineer", change.new_bom_id))
        self.assertEqual(
            self._rows(change.line_ids), {("document", "add", "label.pdf", "")}
        )
        self._apply(change)
        new = change.new_bom_id.with_user(self.operator)
        self.assertEqual(new.pan_document_count, 3)
        shown = self.env["product.document"].with_user(self.operator)
        shown = shown.search(new.action_pan_plm_documents()["domain"])
        self.assertIn("label.pdf", shown.mapped("name"))
        self.assertNotIn("label.pdf", self._product_files())
        # On the current one: for who may write it, and nothing stays when it is refused.
        self.assertIn("data", self._upload("plm-manager", new))
        self.assertEqual(len(self._bom_files_all(new)), 2)
        for login in ("plm-operator", "plm-engineer"):
            self.assertNotIn("data", self._upload(login, new))
        self.assertEqual(len(self._bom_files_all(new)), 2)
        old = len(self._bom_files_all(self.bom))
        self.assertIn("error", self._upload("plm-manager", self.bom))
        self.assertEqual(len(self._bom_files_all(self.bom)), old)

    def _bin(self, login, document):
        """The bin icon next to a file in the messages."""
        attachment = document.ir_attachment_id
        self.authenticate(login, login)
        self.make_jsonrpc_request(
            "/mail/attachment/delete", {"attachment_id": attachment.id}
        )
        return attachment

    def test_bin(self):
        """Not for the files of an old version, or of a change that is applied or scheduled."""
        groups = "pan_plm.group_user,mrp.group_mrp_manager"
        new_test_user(self.env, "plm-both", groups=groups)
        change = self._change()
        self._file(change, "extra.pdf", b"extra")
        extra = self._of(change, "extra.pdf")
        self.assertFalse(self._bin("plm-engineer", extra).exists())
        later = self._change(
            effectivity="date",
            effectivity_date=fields.Datetime.now() + timedelta(days=2),
        )
        self._apply(change)
        later.action_up_to_date()
        later.stage_id = self.ready
        later.action_apply()
        self.assertEqual(later.state, "scheduled")
        old = self.env["product.document"].search(
            [("res_model", "=", "mrp.bom"), ("res_id", "=", self.bom.id)]
        )
        self.assertTrue(old and change.document_ids and later.document_ids)
        for document in (old[0], change.document_ids[0], later.document_ids[0]):
            with mute_logger("odoo.http"), self.assertRaises(JsonRpcException) as said:
                self._bin("plm-both", document)
            self.assertRegex(str(said.exception), "UserError")
            self.assertTrue(document.ir_attachment_id.exists())

    def _bom_files_all(self, bom):
        return self.env["ir.attachment"].search(
            [("res_model", "=", "mrp.bom"), ("res_id", "=", bom.id)]
        )
