import { Component, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { deserializeDateTime, formatDate } from "@web/core/l10n/dates";
import { _t } from "@web/core/l10n/translation";
import { useDebounced } from "@web/core/utils/timing";
import { amount } from "./panels";

/** The day an order is planned, in few words. */
export function when(value) {
    const day = value && deserializeDateTime(value);
    if (!day) {
        return "";
    }
    return day.hasSame(luxon.DateTime.now(), "day") ? _t("Today") : formatDate(day);
}

export class Home extends Component {
    static template = "pan_shop_floor.Home";
    static props = { open: Function };

    setup() {
        this.shopFloor = useService("pan_shop_floor");
        this.action = useService("action");
        this.live = useState(this.shopFloor.state);
    }

    addCenter() {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "mrp.workcenter",
            views: [[false, "form"]],
            target: "current",
        });
    }

    get home() {
        this.live.tick;
        return this.shopFloor.list("home");
    }
}

export class Center extends Component {
    static template = "pan_shop_floor.Center";
    static props = { id: Number, open: Function };

    setup() {
        this.shopFloor = useService("pan_shop_floor");
        this.live = useState(this.shopFloor.state);
        this.state = useState({ search: "", found: null });
        this.amount = amount;
        this.when = when;
        this.look = useDebounced(this.look, 300);
    }

    get list() {
        this.live.tick;
        return this.shopFloor.list(this.props.id);
    }

    get cards() {
        return this.state.found || this.list.orders;
    }

    async look() {
        const search = this.state.search.trim();
        if (!search) {
            this.state.found = null;
            return;
        }
        const args = [this.props.id, this.shopFloor.pass, search];
        try {
            const { orders } = await this.shopFloor.call("orders", args);
            if (search === this.state.search.trim()) {
                this.state.found = orders;
            }
        } catch {
            // No network: in what is on the screen.
            const has = (card) => `${card.order} ${card.name} ${card.product}`.toLowerCase();
            this.state.found = this.list.orders.filter((card) => has(card).includes(search.toLowerCase()));
        }
    }

    waits(card) {
        return this.shopFloor.queue.of(card.id).length > 0;
    }
}
