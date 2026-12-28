# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import human_size

from .mrp_bom import COPYING

CHANGE = "pan.plm.change"
BOM = "mrp.bom"
PRODUCTS = ("product.template", "product.product")
# What counts of a file.
FILE = ("name", "checksum", "url")
# What a list of files that stay as they are does not offer.
CLOSED = dict.fromkeys(("create", "edit", "delete"), False)


class ProductDocument(models.Model):
    """A design file: of the product as it is made now, of one bill of materials of it, of a change, or of the version
    that a change replaced."""

    _name = "product.document"
    _inherit = ["product.document", "pan.plm.origin"]

    pan_change_id = fields.Many2one(
        CHANGE,
        "Engineering Change",
        compute="_compute_pan_change_id",
        store=True,
        index="btree_not_null",
        ondelete="cascade",
    )
    # A copy of a file of the product: applied, it goes back there. The others are of the bill of materials alone.
    pan_of_product = fields.Boolean("File of the Product", copy=False, readonly=True)

    @api.depends("res_model", "res_id")
    def _compute_pan_change_id(self):
        for document in self:
            document.pan_change_id = (
                document.res_id if document.res_model == CHANGE else False
            )

    @api.model
    def _pan_current(self, product, variants, bom, company):
        """The design files a product is made with now: its own, and those of this bill of materials. Without a company:
        of all companies."""
        seen = [("company_id", "in", [False, *company.sudo().parent_ids.ids])]
        # A file that was taken out is archived. The context of a screen that shows archived versions does not bring it back.
        documents = self.sudo().with_context(active_test=True)
        return documents.search(
            [
                ("attached_on_mrp", "=", "bom"),
                *(seen if company else []),
                "|",
                "|",
                *("&", ("res_model", "=", BOM), ("res_id", "in", bom.ids)),
                *("&", ("res_model", "=", PRODUCTS[0]), ("res_id", "=", product.id)),
                *("&", ("res_model", "=", PRODUCTS[1]), ("res_id", "in", variants.ids)),
            ]
        )

    def _pan_copy(self, record, **vals):
        """The same files on another record, that know what they are a copy of."""
        copies = self.browse()
        for document in self.sudo().with_context(**{COPYING: True}):
            copies |= document.copy(
                {
                    "res_model": record._name,
                    "res_id": record.id,
                    "active": True,
                    "attached_on_mrp": "bom",
                    "pan_of_product": document._pan_is_of_product(),
                    **vals,
                }
            )
        return copies

    def _pan_is_of_product(self):
        self.ensure_one()
        return self.res_model in PRODUCTS or self.pan_of_product

    def _pan_file(self):
        """What makes a file another file."""
        self.ensure_one()
        return {name: self[name] for name in ("name", "type", "url", "mimetype", "raw")}

    @api.model
    def _origin_fields(self):
        return [*super()._origin_fields(), "pan_of_product", "pan_change_id"]

    # -- who may, and who has to know -----------------------------------------------------------

    def _pan_check_open(self):
        """The files of a change are written while it is in progress, those of an old version never, and those of a bill of
        materials by who may write it."""
        for document in () if self.env.su else self.sudo():
            change = document.pan_change_id
            if change and change.state != "progress":
                raise UserError(
                    self.env._("%s is not in progress.", change.display_name)
                )
            if document.res_model == BOM:
                bom = self.env[BOM].browse(document.res_id).exists()
                if bom and bom._pan_is_replaced():
                    raise UserError(self.env._("The files of an old version stay."))
                bom.check_access("write")

    def _pan_take_boms(self):
        """A change that is applied at the same moment takes these rows too: the second one looks again."""
        boms = [d.res_id for d in self.sudo() if d.res_model == BOM and d.res_id]
        if boms:
            self.env.cr.execute(
                "UPDATE mrp_bom SET write_date = write_date WHERE id IN %s",
                [tuple(boms)],
            )

    def _pan_changes(self):
        """The open changes that are compared with these files."""
        documents = self.sudo()
        products = self.env["product.template"].sudo()
        for document in documents:
            if document.res_model == PRODUCTS[0]:
                products |= products.browse(document.res_id)
            elif document.res_model == PRODUCTS[1]:
                variant = self.env[PRODUCTS[1]].sudo().browse(document.res_id)
                products |= variant.exists().product_tmpl_id
            elif document.res_model == BOM:
                bom = self.env[BOM].sudo().browse(document.res_id)
                products |= bom.exists().product_tmpl_id
        changes = documents.pan_change_id
        if products:
            changes |= changes.search(
                [
                    ("product_tmpl_id", "in", products.ids),
                    ("state", "in", ("progress", "scheduled")),
                ]
            )
        return changes

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("res_model") == BOM:
                bom = self.env[BOM].sudo().browse(vals.get("res_id")).exists()
                vals.setdefault("company_id", bom.company_id.id)
                if bom and bom._pan_waits():
                    # A version that waits has no files of its own yet: they are with its change.
                    vals.update(res_model=CHANGE, res_id=bom.pan_change_id.id)
            if vals.get("res_model") in (CHANGE, BOM):
                vals["attached_on_mrp"] = "bom"
        documents = super().create(vals_list)
        documents._pan_take_boms()
        documents._pan_check_open()
        documents._pan_changes()._documents_changed()
        return documents

    def write(self, vals):
        self._pan_take_boms()
        self._pan_check_open()
        changes = self._pan_changes()
        result = super().write(vals)
        self._pan_check_open()
        (changes | self._pan_changes())._documents_changed()
        return result

    def unlink(self):
        self._pan_take_boms()
        self._pan_check_open()
        changes = self._pan_changes()
        result = super().unlink()
        changes._documents_changed()
        return result


class IrAttachment(models.Model):
    """The file of a document can be reached without the document: from the messages of a change."""

    _inherit = "ir.attachment"

    def _pan_documents(self):
        ours = self.sudo().filtered(lambda a: a.res_model in (CHANGE, BOM, *PRODUCTS))
        if not ours:
            return self.env["product.document"]
        return (
            self.env["product.document"]
            .with_context(active_test=False)
            .sudo()
            .search([("ir_attachment_id", "in", ours.ids)])
            .sudo(self.env.su)
        )

    def _delete_and_notify(self, message=None):
        """The bin in the messages deletes with all rights, after a look at the file alone."""
        documents = self.sudo(False)._pan_documents()
        documents._pan_take_boms()
        documents._pan_check_open()
        return super()._delete_and_notify(message)

    def write(self, vals):
        counts = {"name", "raw", "datas", "url", "type", "res_model", "res_id"}
        if not counts & vals.keys():
            return super().write(vals)
        documents = self._pan_documents()
        documents._pan_take_boms()
        documents._pan_check_open()
        result = super().write(vals)
        documents._pan_changes()._documents_changed()
        return result

    def unlink(self):
        documents = self._pan_documents()
        documents._pan_take_boms()
        documents._pan_check_open()
        changes = documents._pan_changes()
        result = super().unlink()
        changes._documents_changed()
        return result


class PanPlmSnapshot(models.AbstractModel):
    _inherit = "pan.plm.snapshot"

    @api.model
    def _take_documents(self, documents, known=()):
        """The files as a part of a version, see _take."""
        before = (known or {}).get("document", {})
        keys = self._keys(documents, before)
        return {
            keys[document]: {
                "label": document.name or "",
                "values": {
                    "name": [document.name or "", document.name or ""],
                    "checksum": [
                        document.checksum or False,
                        human_size(document.file_size) or "",
                    ],
                    "url": [document.url or False, document.url or ""],
                },
            }
            for document in documents.with_context(lang=None)
        }


class PanPlmChange(models.Model):
    """The design files of a change: copied when it starts, in place of the current ones when it is applied."""

    _inherit = "pan.plm.change"

    document_ids = fields.One2many(
        "product.document", "pan_change_id", "Documents", copy=False, readonly=True
    )
    document_count = fields.Integer(
        "Documents Count", compute="_compute_document_count"
    )

    @api.depends("document_ids")
    def _compute_document_count(self):
        for change in self:
            change.document_count = len(change._own_documents())

    @api.model
    def _protected_fields(self):
        return super()._protected_fields() | {"document_ids"}

    @api.depends("document_ids.active", *(f"document_ids.{name}" for name in FILE))
    def _compute_difference(self):
        return super()._compute_difference()

    def _own_documents(self):
        """Not what was taken out, also when the screen shows archived records."""
        return self.with_context(active_test=True).document_ids

    def _documents_changed(self):
        """Files have no field to follow on the product: compare again, and ask who approved the other files."""
        changes = self.sudo().exists()
        changes.modified(["base"])
        changes.filtered(lambda c: c.approval_ids.filtered("answer"))._ask_approvers()

    def _current_documents(self, everybody=False):
        """What this change is compared with: the files its company sees. With `everybody` those of all companies."""
        product, bom = self.product_tmpl_id, self.env[BOM]
        if self.apply_on == "bom":
            bom = self._current_bom()
            variants = self.bom_id.product_id
        else:
            variants = product.with_context(active_test=False).product_variant_ids
        return self.env["product.document"]._pan_current(
            product,
            variants,
            bom,
            self.env["res.company"] if everybody else self.company_id,
        )

    def _take_current(self, known=()):
        result = super()._take_current(known)
        Snapshot = self.env["pan.plm.snapshot"].sudo()
        documents = self._current_documents()
        return {**result, "document": Snapshot._take_documents(documents, known)}

    def _take_new(self, known=()):
        result = super()._take_new(known)
        Snapshot = self.env["pan.plm.snapshot"].sudo()
        documents = self.sudo()._own_documents()
        return {**result, "document": Snapshot._take_documents(documents, known)}

    def action_documents(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Documents"),
            "res_model": "product.document",
            "view_mode": "kanban,list,form",
            "domain": [("pan_change_id", "=", self.id)],
            "context": {
                "default_res_model": self._name,
                "default_res_id": self.id,
                "default_company_id": self.company_id.id,
                **({} if self.state == "progress" else CLOSED),
            },
        }

    # -- taking over, see plm_change_update -----------------------------------------------------

    def _part_kinds(self):
        return [*super()._part_kinds(), "document"]

    def _by_key(self, bom, documents):
        result = super()._by_key(bom, documents)
        Snapshot = self.env["pan.plm.snapshot"]
        known = (self.base or {}).get("document", {})
        for document, key in Snapshot._keys(documents, known).items():
            result["document", key] = document
        return result

    def _match_parts(self, current, documents, known):
        result = super()._match_parts(current, documents, known)
        self._match(documents, self._own_documents(), known.get("document", {}))
        return result

    def _copy_part(self, there):
        if there._name == "product.document":
            return there._pan_copy(self, company_id=self.company_id.id)
        return super()._copy_part(there)

    def _values_of(self, there, names):
        if "checksum" not in names:
            return super()._values_of(there, names)
        values = super()._values_of(
            there, [name for name in names if name != "checksum"]
        )
        return {**values, "raw": there.raw, "mimetype": there.mimetype}

    # -- applying -------------------------------------------------------------------------------

    def _apply_documents(self):
        """The current files of the product get the content of this change; what they were goes with the old version. The
        files of the bill of materials itself stay with the old version, and the new one gets its own."""
        self.ensure_one()
        product, base = self.product_tmpl_id, self.base or {}
        known = base.get("document", {})
        Snapshot = self.env["pan.plm.snapshot"]

        def by_key(documents):
            return {key: d for d, key in Snapshot._keys(documents, known).items()}

        current = by_key(self._current_documents())
        ours = by_key(self._own_documents())
        # A bill of materials for all companies: the files of another one are not in this change, and go along as they are.
        everybody = not self.bom_id.company_id
        others = self._current_documents(everybody) - self._current_documents()
        if not current and not ours and not others:
            return
        # Two changes with another file of the product each write nothing the other one reads: this makes the second one look again.
        self.env.cr.execute(
            "UPDATE product_template SET write_date = write_date WHERE id = %s",
            [product.id],
        )
        shared = {
            one: document
            for one, document in current.items()
            if document.res_model != BOM
        }
        if self.bom_id:
            for document in [*shared.values(), *others]:
                home = self.new_bom_id if document.res_model == BOM else self.bom_id
                document._pan_copy(home)
        for one, document in shared.items():
            new = ours.get(one)
            if not new:
                document.active = False
            elif any(document[name] != new[name] for name in FILE):
                if not self.bom_id:
                    document._pan_copy(
                        self.env[document.res_model].browse(document.res_id),
                        active=False,
                    )
                document.write(new._pan_file())
        home = self.bom_id.product_id or product
        for one, document in ours.items():
            if one in shared:
                continue
            if self.new_bom_id and (one in current or not document.pan_of_product):
                company = current.get(one, self.new_bom_id).company_id
                document._pan_copy(self.new_bom_id, company_id=company.id)
            else:
                copy = document._pan_copy(home, company_id=product.company_id.id)
                copy.pan_origin_ref = 0


class PanPlmChangeLine(models.Model):
    _inherit = "pan.plm.change.line"

    kind = fields.Selection(
        selection_add=[("document", "Document")], ondelete={"document": "cascade"}
    )

    @api.model
    def _models(self):
        return {**super()._models(), "document": "product.document"}

    def _compute_field_label(self):
        super()._compute_field_label()
        for line in self:
            if line.kind == "document" and line.field_name == "checksum":
                line.field_label = self.env._("File")
