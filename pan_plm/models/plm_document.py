# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import human_size

from .mrp_bom import COPYING, ORIGIN
from .plm_guard import own_defaults, without

CHANGE = "pan.plm.change"
BOM = "mrp.bom"
PRODUCTS = ("product.template", "product.product")
# What counts of a file.
FILE = ("name", "checksum", "url")
# What a list of files that stay as they are does not offer.
CLOSED = dict.fromkeys(("create", "edit", "delete"), False)


class ProductDocument(models.Model):
    """A design file: of the product as it is made now, of a change, or of the version that a change replaced."""

    _inherit = "product.document"

    pan_change_id = fields.Many2one(
        CHANGE,
        "Engineering Change",
        compute="_compute_pan_change_id",
        store=True,
        index="btree_not_null",
        ondelete="cascade",
    )
    # As on the parts of a bill of materials, see pan.plm.part.
    pan_origin_ref = fields.Integer("Copied from", copy=False, readonly=True)

    @api.depends("res_model", "res_id")
    def _compute_pan_change_id(self):
        for document in self:
            document.pan_change_id = (
                document.res_id if document.res_model == CHANGE else False
            )

    @api.model
    def _pan_current(self, product, variants, company):
        """The design files a product is made with now."""
        return self.sudo().search(
            [
                ("attached_on_mrp", "=", "bom"),
                ("company_id", "in", [False, *company.sudo().parent_ids.ids]),
                "|",
                *("&", ("res_model", "=", PRODUCTS[0]), ("res_id", "=", product.id)),
                *("&", ("res_model", "=", PRODUCTS[1]), ("res_id", "in", variants.ids)),
            ]
        )

    def _pan_copy(self, record, **vals):
        """The same files on another record, that know what they are a copy of."""
        copies = self.browse()
        for document in self.sudo().with_context(**{COPYING: True}):
            copies |= document.copy(
                {"res_model": record._name, "res_id": record.id, "active": True, **vals}
            )
        return copies

    def _pan_file(self):
        """What makes a file another file."""
        self.ensure_one()
        return {name: self[name] for name in ("name", "type", "url", "mimetype", "raw")}

    def copy_data(self, default=None):
        result = super().copy_data(default)
        if self.env.context.get(COPYING):
            for document, vals in zip(self, result, strict=True):
                vals["pan_origin_ref"] = document.id
        return result

    # -- who may, and who has to know -----------------------------------------------------------

    def _pan_check_open(self):
        """The files of a change are written while it is in progress; those of an old version never."""
        for document in () if self.env.su else self.sudo():
            change = document.pan_change_id
            if change and change.state != "progress":
                raise UserError(
                    self.env._("%s is not in progress.", change.display_name)
                )
            if document.res_model == BOM:
                raise UserError(self.env._("The files of an old version stay."))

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
        changes = documents.pan_change_id
        if products:
            changes |= changes.search(
                [
                    ("product_tmpl_id", "in", products.ids),
                    ("state", "in", ("progress", "scheduled")),
                ]
            )
        return changes

    @api.model
    def default_get(self, fields):
        own = ORIGIN | {"pan_change_id"}
        return own_defaults(self, super().default_get(fields), own)

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            own = ORIGIN | {"pan_change_id"}
            vals_list = [without(vals, own) for vals in vals_list]
        for vals in vals_list:
            if vals.get("res_model") == CHANGE:
                vals["attached_on_mrp"] = "bom"
        documents = super().create(vals_list)
        documents._pan_check_open()
        documents._pan_changes()._documents_changed()
        return documents

    def write(self, vals):
        if not self.env.su and (ORIGIN | {"pan_change_id"}) & vals.keys():
            raise UserError(
                self.env._("Versions are only made by engineering changes.")
            )
        self._pan_check_open()
        changes = self._pan_changes()
        result = super().write(vals)
        self._pan_check_open()
        (changes | self._pan_changes())._documents_changed()
        return result

    def unlink(self):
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

    def write(self, vals):
        counts = {"name", "raw", "datas", "url", "type", "res_model", "res_id"}
        if not counts & vals.keys():
            return super().write(vals)
        documents = self._pan_documents()
        documents._pan_check_open()
        result = super().write(vals)
        documents._pan_changes()._documents_changed()
        return result

    def unlink(self):
        documents = self._pan_documents()
        documents._pan_check_open()
        changes = documents._pan_changes()
        result = super().unlink()
        changes._documents_changed()
        return result

    def _post_add_create(self, **kwargs):
        """A file added to a version that waits for its change belongs to that change, not to the product yet."""
        if self.res_model == BOM:
            waiting = self.env[BOM].browse(self.res_id)._is_not_applied()
            if waiting:
                change = waiting.pan_change_id
                self.write({"res_model": CHANGE, "res_id": change.id})
                self.env["product.document"].create({"ir_attachment_id": self.id})
        return super()._post_add_create(**kwargs)


class PanPlmSnapshot(models.AbstractModel):
    _inherit = "pan.plm.snapshot"

    @api.model
    def _take_documents(self, documents, known=()):
        """The files as a part of a version, see _take."""
        before = (known or {}).get("document", {})
        return {
            self._key(document, before): {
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
            change.document_count = len(change.document_ids)

    @api.model
    def _protected_fields(self):
        return super()._protected_fields() | {"document_ids"}

    @api.depends("document_ids.active", *(f"document_ids.{name}" for name in FILE))
    def _compute_difference(self):
        return super()._compute_difference()

    def _documents_changed(self):
        """Files have no field to follow on the product: compare again, and ask who approved the other files."""
        changes = self.sudo().exists()
        changes.modified(["base"])
        changes.filtered(lambda c: c.approval_ids.filtered("answer"))._ask_approvers()

    def _current_documents(self):
        product = self.product_tmpl_id
        if self.apply_on == "bom":
            variants = self.bom_id.product_id
        else:
            variants = product.with_context(active_test=False).product_variant_ids
        return self.env["product.document"]._pan_current(
            product, variants, self.company_id
        )

    def _take_current(self, known=()):
        result = super()._take_current(known)
        Snapshot = self.env["pan.plm.snapshot"].sudo()
        documents = self._current_documents()
        return {**result, "document": Snapshot._take_documents(documents, known)}

    def _take_new(self, known=()):
        result = super()._take_new(known)
        Snapshot = self.env["pan.plm.snapshot"].sudo()
        documents = self.sudo().document_ids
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
        for document in documents:
            result["document", Snapshot._key(document, known)] = document
        return result

    def _match_parts(self, current, documents, known):
        result = super()._match_parts(current, documents, known)
        self._match(documents, self.document_ids, known.get("document", {}))
        return result

    def _copy_part(self, there):
        if there._name == "product.document":
            return there._pan_copy(self, company_id=self.company_id.id)
        return super()._copy_part(there)

    def _take_value(self, mine, there, name):
        if name == "checksum":
            mine.write({"raw": there.raw, "mimetype": there.mimetype})
        else:
            super()._take_value(mine, there, name)

    # -- applying -------------------------------------------------------------------------------

    def _apply_documents(self):
        """The current files get the content of this change. What they were goes with the old version."""
        self.ensure_one()
        product, base = self.product_tmpl_id, self.base or {}
        known = base.get("document", {})
        key = self.env["pan.plm.snapshot"]._key
        current = {key(d, known): d for d in self._current_documents()}
        ours = {key(d, known): d for d in self.document_ids}
        if not current and not ours:
            return
        # Two changes that both add a file write nothing the other one reads: this makes the second one look again.
        self.env.cr.execute(
            "UPDATE product_template SET write_date = write_date WHERE id = %s",
            [product.id],
        )
        if self.bom_id:
            for document in current.values():
                document._pan_copy(self.bom_id)
        for one, document in current.items():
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
            if one not in current:
                copy = document._pan_copy(home, company_id=product.company_id.id)
                copy.pan_origin_ref = 0


class MrpBom(models.Model):
    _inherit = "mrp.bom"

    pan_document_count = fields.Integer(
        "Documents", compute="_compute_pan_document_count"
    )

    def _compute_pan_document_count(self):
        for bom in self:
            bom.pan_document_count = len(bom._pan_documents())

    def _pan_is_replaced(self):
        self.ensure_one()
        bom = self.sudo()
        return not bom.active and any(c.state == "done" for c in bom.pan_change_ids)

    def _pan_waits(self):
        """Never used, or not yet: its files are still with its change."""
        self.ensure_one()
        change = self.sudo().pan_change_id
        return change.new_bom_id == self and change.state != "done"

    def _pan_documents(self):
        """The design files of this version: of the change that makes it, of the product, or as they were when it was
        replaced."""
        self.ensure_one()
        bom = self.sudo()
        Document = self.env["product.document"].sudo()
        if bom._pan_waits():
            return bom.pan_change_id.document_ids
        if bom._pan_is_replaced():
            return Document.search([("res_model", "=", BOM), ("res_id", "=", bom.id)])
        return Document._pan_current(
            bom.product_tmpl_id,
            bom.product_id,
            bom.company_id or self.env.company,
        )

    def _get_extra_attachments(self):
        """Odoo shows the files of the product with every version."""
        ours = self.filtered(lambda b: b._pan_waits() or b._pan_is_replaced())
        result = super(MrpBom, self - ours)._get_extra_attachments()
        for bom in ours:
            result |= bom._pan_documents().ir_attachment_id.sudo(self.env.su)
        return result

    def action_pan_documents(self):
        self.ensure_one()
        if self._pan_waits():
            return self.pan_change_id.action_documents()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Documents"),
            "res_model": "product.document",
            "view_mode": "kanban,list,form",
            "domain": [("id", "in", self._pan_documents().ids)],
            "context": CLOSED,
        }


class MrpProduction(models.Model):
    _inherit = "mrp.production"

    pan_document_count = fields.Integer(related="bom_id.pan_document_count")

    def action_pan_documents(self):
        """The files of the version this order was made with."""
        self.ensure_one()
        return self.bom_id.action_pan_documents()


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
