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

/** One work order in a list. */
export class Card extends Component {
    static template = "pan_shop_floor.Card";
    static props = { card: Object, open: Function };

    setup() {
        this.shopFloor = useService("pan_shop_floor");
        this.live = useState(this.shopFloor.state);
        this.amount = amount;
        this.when = when;
    }

    get waits() {
        this.live.tick;
        return this.shopFloor.queue.of(this.props.card.id).length > 0;
    }

    get people() {
        const { assigned, running } = this.props.card;
        return running.length ? running.map((one) => one.name) : assigned;
    }
}

export class Home extends Component {
    static template = "pan_shop_floor.Home";
    static components = { Card };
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
    static components = { Card };
    static props = { id: Number, open: Function };

    setup() {
        this.shopFloor = useService("pan_shop_floor");
        this.live = useState(this.shopFloor.state);
        this.state = useState({ search: "", found: null });
        this.look = useDebounced(this.look, 300);
    }

    get list() {
        this.live.tick;
        return this.shopFloor.list(this.props.id);
    }

    /** What is assigned to who stands here first. */
    get parts() {
        const cards = this.state.found || this.list.orders;
        const mine = cards.filter((card) => card.mine);
        const others = cards.filter((card) => !card.mine);
        const title = _t("Other Work Orders");
        return mine.length
            ? [{ title: _t("My Work"), cards: mine }, { title, cards: others }].filter((part) => part.cards.length)
            : [{ title: "", cards: others }];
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
}
