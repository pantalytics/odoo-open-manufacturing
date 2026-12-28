import { Component, useState } from "@odoo/owl";
import { Order } from "@pan_shop_floor/app/order";
import { Panel, PictureButton } from "@pan_shop_floor/app/panels";
import { patch } from "@web/core/utils/patch";

/** What is sent for what was filled in, or nothing when it does not say enough yet. */
export function suggestion({ what, title, note, picture }, step) {
    const values = { what, note: note.trim(), picture };
    if (what === "step") {
        return step && (values.note || picture) ? { ...values, step: step.id } : null;
    }
    if (what === "new") {
        return title.trim() ? { ...values, title: title.trim() } : null;
    }
    return values.note ? values : null;
}

export class SuggestPanel extends Component {
    static template = "pan_shop_floor_plm.SuggestPanel";
    static components = { Panel, PictureButton };
    static props = { step: { type: [Object, { value: null }], optional: true }, onDone: Function, close: Function };

    setup() {
        this.state = useState({ what: this.props.step ? "step" : "new", title: "", note: "", picture: "" });
    }

    get values() {
        return suggestion(this.state, this.props.step);
    }
}

Order.components = { ...Order.components, SuggestPanel };

patch(Order.prototype, {
    suggest(values) {
        this.tap("suggest", values, values.title || values.note.split("\n")[0]);
    },
});
