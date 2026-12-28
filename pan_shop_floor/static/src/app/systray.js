import { Component, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

/** Taps that wait are only sent while a page of Odoo is open: so every screen of it says that there are some. */
export class WaitingTaps extends Component {
    static template = "pan_shop_floor.WaitingTaps";
    static props = {};

    setup() {
        this.shopFloor = useService("pan_shop_floor");
        this.action = useService("action");
        this.live = useState(this.shopFloor.state);
    }

    get count() {
        this.live.tick;
        const { entries, problems } = this.shopFloor.queue;
        return entries.length + problems.length;
    }

    open() {
        this.action.doAction("pan_shop_floor.app", { clearBreadcrumbs: true });
    }
}

registry.category("systray").add("pan_shop_floor.waiting", { Component: WaitingTaps }, { sequence: 1 });
