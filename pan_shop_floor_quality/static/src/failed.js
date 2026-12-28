import { Component, useState } from "@odoo/owl";
import { patch } from "@web/core/utils/patch";
import { Step } from "@pan_shop_floor/app/order";
import { Numpad, Panel } from "@pan_shop_floor/app/panels";

/** What a tap on a failure location sends: all of it, how many, or which serial numbers. */
export function failedValues({ total, lots }, { value, chosen }) {
    if (lots.length) {
        return chosen.length && chosen.length < lots.length ? { lots: Object.fromEntries(chosen.map((name) => [name, 1])) } : {};
    }
    return value < total ? { quantity: value } : {};
}

/** How many failed, or which serial numbers. */
export class FailedPanel extends Component {
    static template = "pan_shop_floor_quality.FailedPanel";
    static components = { Numpad, Panel };
    static props = { from: Object, location: Object, onDone: Function, close: Function };

    setup() {
        this.state = useState({ value: this.props.from.total, chosen: [] });
    }

    toggle(name) {
        const { chosen } = this.state;
        this.state.chosen = chosen.includes(name) ? chosen.filter((one) => one !== name) : [...chosen, name];
    }

    get ready() {
        const { total, lots } = this.props.from;
        const { value, chosen } = this.state;
        return lots.length ? chosen.length > 0 : value > 0 && value <= total;
    }

    done() {
        this.props.onDone(failedValues(this.props.from, this.state));
    }
}

patch(Step.prototype, {
    setup() {
        super.setup();
        this.failed = useState({ location: null });
    },

    moveTo(location) {
        if (this.props.step.failed_from?.total > 1) {
            this.failed.location = location;
        } else {
            this.move(location, {});
        }
    },

    move(location, values) {
        this.failed.location = null;
        this.props.tap("location", { step: this.props.step.id, location: location.id, ...values }, location.name);
    },
});

Step.components = { ...Step.components, FailedPanel };
