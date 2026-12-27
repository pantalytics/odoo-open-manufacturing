import { registry } from "@web/core/registry";
import { X2ManyField, x2ManyField } from "@web/views/fields/x2many/x2many_field";
import { ListRenderer } from "@web/views/list/list_renderer";

/** A list with a few lines in a dialog. On a phone the cells of a line are below each other, with their names. */
export class StackedListRenderer extends ListRenderer {
    static recordRowTemplate = "pan_quality.StackedRow";

    get getEmptyRowIds() {
        return [];
    }

    /** Nothing for a cell that has nothing to read or to fill in: a phone leaves it out. */
    nameOfCell(column, record, isInvisible) {
        const empty = !record.data[column.name] && this.isCellReadonly(column, record);
        return !isInvisible && !empty && column.label;
    }
}

export class StackedListField extends X2ManyField {
    static components = { ...X2ManyField.components, ListRenderer: StackedListRenderer };
}

registry.category("fields").add("pan_stacked_list", { ...x2ManyField, component: StackedListField });
