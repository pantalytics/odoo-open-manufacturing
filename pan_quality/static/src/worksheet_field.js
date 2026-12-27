import { Component, useEffect, useRef } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { hidePDFJSButtons } from "@web/core/utils/pdfjs";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

/** The PDF of a check, at its page. On the check itself, and on a dialog about a check. */
export class WorksheetField extends Component {
    static template = "pan_quality.WorksheetField";
    static props = { ...standardFieldProps };

    setup() {
        this.frame = useRef("frame");
        useEffect(
            (el) => {
                if (el) {
                    hidePDFJSButtons(el, { hidePresentation: true });
                }
            },
            () => [this.frame.el]
        );
    }

    get url() {
        const { record, name } = this.props;
        const check = "check_id" in record.data ? record.data.check_id?.id : record.resId;
        if (!check) {
            return null;
        }
        const file = encodeURIComponent(`/web/content/pan.quality.check/${check}/worksheet_document`);
        return `/web/static/lib/pdfjs/web/viewer.html?file=${file}#page=${record.data[name] || 1}`;
    }
}

registry.category("fields").add("pan_worksheet", { component: WorksheetField, supportedTypes: ["integer"] });
