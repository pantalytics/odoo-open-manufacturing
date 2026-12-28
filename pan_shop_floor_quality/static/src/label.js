import { Component, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";
import { Step } from "@pan_shop_floor/app/order";

/** Prints the label of a step. Only what was printed is passed. */
export class Label extends Component {
    static template = "pan_shop_floor_quality.Label";
    static props = { step: Object, onPrinted: Function };

    setup() {
        this.shopFloor = useService("pan_shop_floor");
        this.action = useService("action");
        this.state = useState({ busy: false, message: "" });
    }

    async print() {
        Object.assign(this.state, { busy: true, message: "" });
        const { step, onPrinted } = this.props;
        try {
            await this.action.doAction(await this.shopFloor.call("label", [step.id]));
            if (step.state === "none") {
                onPrinted();
            }
        } catch (error) {
            this.state.message = error.data?.message || _t("No network");
        }
        this.state.busy = false;
    }
}

Step.components = { ...Step.components, Label };
