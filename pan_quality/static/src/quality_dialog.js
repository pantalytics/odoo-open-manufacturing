import { onMounted, onWillUnmount } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { formView } from "@web/views/form/form_view";

const DOUBLE_CLICK = 500;

/**
 * The next check comes where the last one was, with its buttons under the pointer. Until a double click is over they do
 * nothing. Gives back what ends it earlier.
 */
export function holdButtons(modal) {
    const buttons = [...modal.querySelectorAll(".modal-footer button:not([disabled])")];
    const focused = buttons.find((button) => button === document.activeElement);
    for (const button of buttons) {
        button.disabled = true;
    }
    const timer = setTimeout(() => {
        for (const button of buttons) {
            button.disabled = false;
        }
        if (document.activeElement === document.body) {
            focused?.focus();
        }
    }, DOUBLE_CLICK);
    return () => clearTimeout(timer);
}

export class QualityDialogController extends formView.Controller {
    setup() {
        super.setup();
        let stop;
        onMounted(() => {
            const modal = this.rootRef.el.closest(".modal");
            stop = modal && holdButtons(modal);
        });
        onWillUnmount(() => stop?.());
    }
}

registry.category("views").add("pan_quality_dialog", { ...formView, Controller: QualityDialogController });
