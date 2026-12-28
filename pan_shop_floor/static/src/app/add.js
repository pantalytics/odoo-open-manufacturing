import { Component, onMounted, onWillStart, onWillUnmount, useRef, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { useDebounced } from "@web/core/utils/timing";
import { amount, Numpad, Panel } from "./panels";

/** A component or a by-product that was not planned: which, how much, and of which lot. */
export class AddProductPanel extends Component {
    static template = "pan_shop_floor.AddProductPanel";
    static components = { Numpad, Panel };
    static props = { title: String, order: Object, byproduct: { type: Boolean, optional: true }, onDone: Function, close: Function };

    setup() {
        this.shopFloor = useService("pan_shop_floor");
        this.amount = amount;
        this.input = useRef("search");
        this.state = useState({ search: "", found: null, offline: false, product: null, qty: 1, lot: "" });
        this.look = useDebounced(() => this.find(), 300);
        const scanned = (ev) => this.scanned(ev.detail.barcode);
        onMounted(() => {
            this.input.el.focus();
            this.shopFloor.barcode.addEventListener("barcode_scanned", scanned);
        });
        onWillUnmount(() => this.shopFloor.barcode.removeEventListener("barcode_scanned", scanned));
    }

    async find() {
        const search = this.state.search.trim();
        const { id } = this.props.order;
        try {
            const found = search ? await this.shopFloor.call("products", [id, search, this.props.byproduct]) : null;
            if (search === this.state.search.trim()) {
                Object.assign(this.state, { found, offline: false });
            }
        } catch {
            Object.assign(this.state, { found: null, offline: true });
        }
    }

    async scanned(code) {
        if (this.state.product) {
            this.state.lot = code;
            return;
        }
        this.state.search = code;
        await this.find();
        if (this.state.found?.length === 1) {
            this.choose(this.state.found[0]);
        }
    }

    choose(product) {
        Object.assign(this.state, { product, qty: 1, lot: "" });
    }

    get ready() {
        const { product, qty, lot } = this.state;
        return qty && (product.tracking === "none" || lot.trim());
    }

    confirm() {
        const { product, qty, lot } = this.state;
        const values = { product: product.id, qty };
        if (product.tracking !== "none") {
            values.lot = lot.trim();
        }
        this.props.onDone(values, product.name);
    }
}

export class AddWorkorderPanel extends Component {
    static template = "pan_shop_floor.AddWorkorderPanel";
    static components = { Panel };
    static props = { order: Object, onDone: Function, close: Function };

    setup() {
        this.shopFloor = useService("pan_shop_floor");
        this.input = useRef("name");
        this.workorders = this.props.order.workorders.filter((one) => one.state !== "cancel");
        const own = this.workorders.find((one) => one.id === this.props.order.id);
        this.state = useState({
            name: "",
            after: (own || this.workorders.at(-1))?.id,
            workcenter: null,
            minutes: "",
            places: [],
        });
        onWillStart(async () => {
            this.state.places = await this.shopFloor.call("places", [this.props.order.id]).catch(() => []);
            const here = this.state.places.find((one) => one.id === this.props.order.workcenter.id);
            this.state.workcenter = (here || this.state.places[0])?.id || null;
        });
        onMounted(() => this.input.el.focus());
    }

    confirm() {
        const { name, after, workcenter, minutes } = this.state;
        const values = { name: name.trim(), workcenter, after: after || null };
        if (Number(minutes) > 0) {
            values.minutes = Number(minutes);
        }
        this.props.onDone(values);
    }
}

export class NotePanel extends Component {
    static template = "pan_shop_floor.NotePanel";
    static components = { Panel };
    static props = { onDone: Function, close: Function };

    setup() {
        this.state = useState({ text: "" });
        this.input = useRef("text");
        onMounted(() => this.input.el.focus());
    }
}
