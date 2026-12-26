# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import hashlib
import json

from odoo import api, models
from odoo.tools import html2plaintext

HEAD = (
    "code",
    "product_qty",
    "product_uom_id",
    "type",
    "picking_type_id",
    "ready_to_produce",
    "consumption",
    "allow_operation_dependencies",
    "produce_delay",
    "days_to_prepare_mo",
    "enable_batch_size",
    "batch_size",
)
LINE = (
    "product_id",
    "product_qty",
    "product_uom_id",
    "operation_id",
    "bom_product_template_attribute_value_ids",
)
OPERATION = (
    "name",
    "sequence",
    "workcenter_id",
    "time_mode",
    "time_mode_batch",
    "time_cycle_manual",
    "cost_mode",
    "blocked_by_operation_ids",
    "bom_product_template_attribute_value_ids",
)
# What a version consists of: the field on the bill of materials, and what counts of each record.
PARTS = {
    "operation": ("operation_ids", OPERATION),
    "component": ("bom_line_ids", LINE),
    "byproduct": ("byproduct_ids", (*LINE, "cost_share")),
}
MODELS = {
    "bom": "mrp.bom",
    "operation": "mrp.routing.workcenter",
    "component": "mrp.bom.line",
    "byproduct": "mrp.bom.byproduct",
}


def head(env):
    """With what another module adds to a bill of materials and an approver has to see."""
    more = ("subcontractor_ids",)
    return (*HEAD, *(name for name in more if name in env["mrp.bom"]._fields))


def watched(prefix, env):
    """The fields a change follows, for @api.depends."""
    names = [f"{prefix}.{name}" for name in head(env)]
    for field, fields in PARTS.values():
        names += [f"{prefix}.{field}", f"{prefix}.{field}.pan_origin_ref"]
        names += [f"{prefix}.{field}.{name}" for name in fields]
    return [*names, f"{prefix}.operation_ids.active"]


class PanPlmSnapshot(models.AbstractModel):
    """A bill of materials as plain values, to compare two versions, and to know later what one looked like."""

    _name = "pan.plm.snapshot"
    _description = "Version of a bill of materials as values"

    @api.model
    def _take(self, bom, known=()):
        """{kind: {key: {"label": .., "values": {field: [raw, shown]}}}}. The key of a record is the id of what it was
        copied from, as far back as `known` goes: the same part has the same key in every version."""
        bom = bom.with_context(active_test=False, lang=None)
        if not bom:
            return {}
        keys = {}
        result = {"bom": {"bom": self._one(bom, head(self.env), keys)}}
        for kind, (field, names) in PARTS.items():
            records = self._records(bom, field)
            for record in records:
                keys[record] = self._key(record, (known or {}).get(kind, {}))
            result[kind] = {keys[r]: self._one(r, names, keys) for r in records}
        return result

    @api.model
    def _records(self, bom, field):
        records = bom[field]
        return records.filtered("active") if "active" in records._fields else records

    @api.model
    def _key(self, record, known):
        seen = record
        while seen:
            if str(seen.id) in known:
                return str(seen.id)
            origin = seen.pan_origin_ref
            seen = seen.browse(origin).exists() if origin else seen.browse()
            if origin and str(origin) in known:
                return str(origin)
        return str(record.id)

    @api.model
    def _one(self, record, names, keys):
        return {
            "label": record.display_name or "",
            "values": {name: self._value(record, name, keys) for name in names},
        }

    @api.model
    def _value(self, record, name, keys):
        field = record._fields[name]
        value = record[name]
        if field.relational:
            raw = sorted(str(keys.get(one, one.id)) for one in value)
            return [raw, ", ".join(one.display_name or "" for one in value)]
        if field.type == "float":
            shown = f"{value:.6f}".rstrip("0").rstrip(".")
            return [float(shown), shown]
        if field.type == "integer":
            return [value, str(value)]
        if field.type == "boolean":
            return [value, "✓" if value else ""]
        if field.type == "html":
            return [str(value or ""), html2plaintext(value or "").strip()[:200]]
        return [value or False, str(value or "")]

    @api.model
    def _label(self, kind, one):
        product = one["values"].get("product_id")
        return product[1] if product else one["label"]

    @api.model
    def _difference(self, old, new):
        """A list of what is different: one row per field that changed, one per part that came or went."""
        return [row for _key, row in self._keyed_difference(old, new)]

    @api.model
    def _keyed_difference(self, old, new):
        """The same, each with the key of its part."""
        rows = []
        for kind in dict.fromkeys([*old, *new]):
            before, after = old.get(kind, {}), new.get(kind, {})
            for key in dict.fromkeys([*before, *after]):
                one, two = before.get(key), after.get(key)
                if one and two:
                    for name, value in two["values"].items():
                        # A change that was started before a field counted says nothing about it.
                        was = one["values"].get(name, value)
                        if was[0] != value[0]:
                            row = {
                                "kind": kind,
                                "action": "update",
                                "name": self._label(kind, two),
                                "field_name": name,
                                "old_value": was[1],
                                "new_value": value[1],
                            }
                            rows.append((key, row))
                    continue
                row = {
                    "kind": kind,
                    "action": "add" if two else "remove",
                    "name": self._label(kind, one or two),
                    "field_name": False,
                    "old_value": self._amount(one),
                    "new_value": self._amount(two),
                }
                rows.append((key, row))
        return rows

    @api.model
    def _amount(self, one):
        values = (one or {}).get("values", {})
        names = ("product_qty", "product_uom_id", "workcenter_id", "time_cycle_manual")
        return " ".join(values[n][1] for n in names if n in values and values[n][1])

    @api.model
    def _fingerprint(self, *values):
        text = json.dumps(values, sort_keys=True, default=str)
        return hashlib.sha256(text.encode()).hexdigest()
