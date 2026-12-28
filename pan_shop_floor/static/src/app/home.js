import { Component, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { deserializeDateTime, formatDate } from "@web/core/l10n/dates";
import { browser } from "@web/core/browser/browser";
import { _t } from "@web/core/l10n/translation";
import { useDebounced } from "@web/core/utils/timing";
import { isAvailable } from "../core/overlay";
import { amount, Panel } from "./panels";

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

    get available() {
        const { state, date } = this.props.card.available || {};
        const expected = date && [_t("Expected"), when(date)].join(" ");
        return { available: _t("Available"), missing: _t("Not Available"), expected }[state];
    }

    get people() {
        const { assigned, running } = this.props.card;
        return running.length ? running.map((one) => one.name) : assigned;
    }
}

export class Home extends Component {
    static template = "pan_shop_floor.Home";
    static components = { Card, Panel };
    static props = { open: Function };

    setup() {
        this.shopFloor = useService("pan_shop_floor");
        this.action = useService("action");
        this.live = useState(this.shopFloor.state);
        this.pwa = useService("pwa");
        this.state = useState({ chosen: null, centers: this.shopFloor.read("centers", null) });
    }

    /** Those this tablet shows; one that is new, too, when nobody chose. */
    get centers() {
        const { workcenters } = this.home;
        const found = workcenters.filter((center) => this.state.centers?.includes(center.id));
        return found.length ? found : workcenters;
    }

    choose() {
        this.state.chosen = this.centers.map((center) => center.id);
    }

    toggle({ id }) {
        const { chosen } = this.state;
        this.state.chosen = chosen.includes(id) ? chosen.filter((one) => one !== id) : [...chosen, id];
    }

    keep() {
        const { chosen } = this.state;
        const all = this.home.workcenters.every((center) => chosen.includes(center.id));
        Object.assign(this.state, { centers: all ? null : chosen, chosen: null });
        this.shopFloor.write("centers", this.state.centers);
    }

    get canInstall() {
        return !this.pwa.isScopedApp;
    }

    /** Odoo's own page to install one app. */
    install() {
        const path = encodeURIComponent("scoped_app/shop-floor");
        browser.open(`/scoped_app?app_id=pan_shop_floor&path=${path}`);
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
    static props = { id: [Number, String], open: Function };

    setup() {
        this.shopFloor = useService("pan_shop_floor");
        this.live = useState(this.shopFloor.state);
        this.state = useState({ search: "", found: null, available: false });
        this.look = useDebounced(this.look, 300);
    }

    get list() {
        this.live.tick;
        return this.shopFloor.list(this.props.id);
    }

    get cards() {
        const cards = this.state.found || this.list.orders;
        return this.state.available ? cards.filter(isAvailable) : cards;
    }

    toggleAvailable() {
        this.state.available = !this.state.available;
        this.look();
    }

    /** What is assigned to who stands here first. */
    get parts() {
        const { cards } = this;
        const mine = cards.filter((card) => card.mine);
        const others = cards.filter((card) => !card.mine);
        const title = _t("Other Work Orders");
        return mine.length
            ? [{ title: _t("My Work"), cards: mine }, { title, cards: others }].filter((part) => part.cards.length)
            : [{ title: "", cards: others }];
    }

    async look() {
        const search = this.state.search.trim();
        const { available } = this.state;
        // What is on the screen is filtered here; the server knows more than the first 100.
        if (!search && !(available && this.list.more)) {
            this.state.found = null;
            return;
        }
        try {
            const { orders } = await this.shopFloor.readList(this.props.id, search, available);
            if (search === this.state.search.trim() && available === this.state.available) {
                this.state.found = orders;
            }
        } catch {
            // No network: in what is on the screen.
            const has = (card) => `${card.order} ${card.name} ${card.product}`.toLowerCase();
            this.state.found = this.list.orders.filter((card) => has(card).includes(search.toLowerCase()));
        }
    }
}
