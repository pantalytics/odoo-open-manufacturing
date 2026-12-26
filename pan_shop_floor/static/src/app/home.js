import { Component, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { amount } from "./panels";

export class Home extends Component {
    static template = "pan_shop_floor.Home";
    static props = { open: Function };

    setup() {
        this.shopFloor = useService("pan_shop_floor");
        this.live = useState(this.shopFloor.state);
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
        this.amount = amount;
    }

    get list() {
        this.live.tick;
        return this.shopFloor.list(this.props.id);
    }

    waits(card) {
        return this.shopFloor.queue.of(card.id).length > 0;
    }
}
