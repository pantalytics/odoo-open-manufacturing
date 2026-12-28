import { Component, useState } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { useService } from "@web/core/utils/hooks";
import { Panel } from "./panels";

/** What waits for the network, what was refused and what the server asks. */
export class Status extends Component {
    static template = "pan_shop_floor.Status";
    static components = { Panel };
    static props = {};

    setup() {
        this.shopFloor = useService("pan_shop_floor");
        this.live = useState(this.shopFloor.state);
        this.state = useState({ open: false });
    }

    get queue() {
        this.live.tick; // read again when something changed
        return this.shopFloor.queue;
    }

    get question() {
        return this.queue.problems.find((entry) => entry.problem.options?.length);
    }

    get refused() {
        return this.queue.problems.filter((entry) => !entry.problem.options?.length);
    }

    reload() {
        browser.location.reload();
    }
}
