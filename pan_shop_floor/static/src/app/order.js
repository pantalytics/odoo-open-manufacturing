import { Component, markup, onWillUnmount, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { useBus, useService } from "@web/core/utils/hooks";
import { deserializeDateTime, formatDateTime } from "@web/core/l10n/dates";
import { missing, nextStep } from "../core/overlay";
import { AddProductPanel, AddWorkorderPanel, NotePanel } from "./add";
import { Card } from "./home";
import { AlertPanel, amount, AmountPanel, ChoicePanel, DonePanel, LotPanel, Numpad, PictureButton } from "./panels";

const two = (number) => String(Math.floor(number)).padStart(2, "0");

/** 75 minutes: 1:15:00 */
export function clock(minutes) {
    const seconds = Math.max(0, Math.round(minutes * 60));
    return `${Math.floor(seconds / 3600)}:${two((seconds / 60) % 60)}:${two(seconds % 60)}`;
}

export class Step extends Component {
    static template = "pan_shop_floor.Step";
    static components = { Numpad, PictureButton };
    static props = { step: Object, tap: Function };

    setup() {
        this.amount = amount;
        this.state = useState({ value: null, picture: "", note: "", noting: false });
    }

    get note() {
        return markup(this.props.step.note);
    }

    get failureMessage() {
        return markup(this.props.step.failure_message);
    }

    give(result) {
        const values = { step: this.props.step.id };
        if (result) {
            values.result = result;
        }
        if (this.props.step.type === "measure" && result !== "fail") {
            values.measure = this.state.value;
        }
        if (this.state.picture) {
            values.picture = this.state.picture;
        }
        if (this.state.note.trim()) {
            values.note = this.state.note.trim();
        }
        this.props.tap("step", values, this.props.step.title);
    }

    get canConfirm() {
        const { type } = this.props.step;
        return type === "measure" ? this.state.value !== null : type !== "picture" || Boolean(this.state.picture);
    }
}

export class Order extends Component {
    static template = "pan_shop_floor.Order";
    static components = {
        AddProductPanel,
        AddWorkorderPanel,
        AlertPanel,
        AmountPanel,
        Card,
        ChoicePanel,
        DonePanel,
        LotPanel,
        NotePanel,
        Step,
    };
    static props = { id: [Number, String], open: Function };

    setup() {
        this.shopFloor = useService("pan_shop_floor");
        this.action = useService("action");
        this.live = useState(this.shopFloor.state);
        this.state = useState({ step: null, panel: null, now: Date.now() });
        this.asked = new Set(); // for which component Done opened its lots already
        this.amount = amount;
        this.clock = clock;
        useBus(this.shopFloor.barcode, "barcode_scanned", (ev) => this.scanned(ev.detail.barcode));
        const timer = setInterval(() => (this.state.now = Date.now()), 1000);
        onWillUnmount(() => clearInterval(timer));
    }

    get order() {
        this.live.tick;
        return this.shopFloor.order(this.props.id);
    }

    get isOpen() {
        return ["ready", "progress", "blocked"].includes(this.order.state);
    }

    /** An order without work orders: everything is on its own screen. */
    get isWhole() {
        return this.order.by_order && !this.order.workorders.length;
    }

    get minutes() {
        const { minutes, running, read } = this.order;
        return minutes + (running.length ? Math.max(0, this.state.now - read) / 60000 : 0);
    }

    /** Whose time runs here besides my own. */
    get others() {
        return this.order.running.filter((one) => !one.mine);
    }

    get canUndo() {
        const { mine, undo, read, waiting } = this.order;
        return mine && !waiting.start && undo * 1000 > this.state.now - read;
    }

    start() {
        if (this.order.sign_in && !this.shopFloor.operator) {
            this.env.signInFirst();
            return;
        }
        this.tap("start", {}, _t("Start"));
    }

    get step() {
        const { steps } = this.order;
        return steps.find((step) => step.id === this.state.step) || nextStep(this.order) || null;
    }

    get todo() {
        return this.order.steps.filter((step) => step.blocks && !step.waiting).length;
    }

    stepIcon(step) {
        if (step.waiting) {
            return "fa-clock-o text-warning";
        }
        if (step.state === "pass") {
            return "fa-check-circle text-success";
        }
        if (step.state === "fail") {
            return step.blocks ? "fa-times-circle text-danger" : "fa-exclamation-circle text-warning";
        }
        return "fa-circle-o";
    }

    /** What the button says, for the screen that says what waits or what is asked. */
    label(kind) {
        return {
            pause: _t("Pause"),
            undo_start: _t("Undo Start"),
            undo_done: _t("Undo Done"),
            done: _t("Done"),
            close: _t("Close Production"),
            lot: _t("Generate"),
            note: _t("Log Note"),
        }[kind] || "";
    }

    tap(kind, values = {}, label = this.label(kind)) {
        this.state.panel = null;
        this.state.step = null;
        this.shopFloor.tap(kind, this.order, values, label);
    }

    open(type, record = null) {
        this.state.panel = { type, record };
    }

    close() {
        this.state.panel = null;
    }

    scanned(code) {
        if (this.state.panel || !this.order.is_open) {
            return;
        }
        const component = this.order.components.find((one) => one.barcode === code && !one.done);
        if (component) {
            this.open("component", component);
        }
    }

    pressDone() {
        if (this.order.sign_in && !this.shopFloor.operator) {
            this.env.signInFirst();
            return;
        }
        const first = missing(this.order, this.asked);
        if (first?.what === "step") {
            this.state.step = first.step.id;
            document.querySelector(".o_pan_floor_step")?.scrollIntoView({ block: "nearest" });
        } else if (first) {
            this.asked.add(first.component?.id);
            this.open(first.what, first.component);
        } else if (this.isWhole) {
            this.open("close");
        } else {
            this.open("done");
        }
    }

    get doneAmount() {
        return this.order.made || this.order.qty;
    }

    setComponent(component, { name, value }) {
        const values = { move: component.id, qty: component.tracking === "serial" ? 1 : value };
        if (component.tracking === "none") {
            values.seen = component.used;
        } else {
            const lot = component.lots.find((one) => one.name === name);
            Object.assign(values, { lot: name, seen: lot?.picked ? lot.qty : 0 });
        }
        this.tap("component", values, component.product);
    }

    left(component) {
        return Math.max(component.needed - component.used, 0);
    }

    setLot(name) {
        this.tap("lot", { name, seen: this.order.lots[0] || null }, name);
    }

    scrap(component, value, name) {
        this.tap("scrap", { product: component.product_id, qty: value, lot: name || null }, _t("Scrap"));
    }

    at(note) {
        return formatDateTime(deserializeDateTime(note.at), { showSeconds: false });
    }

    /** What is not done every day. */
    get more() {
        const { by_order, can_add_byproduct, can_open, waiting } = this.order;
        const isGoods = this.isWhole || !by_order;
        return [
            isGoods && { id: "add_component", name: _t("Add Component") },
            isGoods && can_add_byproduct && { id: "add_byproduct", name: _t("Add By-Product") },
            { id: "add_workorder", name: _t("Add Work Order") },
            !by_order && this.isOpen && !waiting.done && { id: "move", name: _t("Move to Another Work Center") },
            { id: "note", name: _t("Log Note") },
            can_open && { id: "manufacturing", name: _t("Open Manufacturing Order") },
        ].filter(Boolean);
    }

    async chooseMore({ id }) {
        if (id === "manufacturing") {
            this.action.doAction({
                type: "ir.actions.act_window",
                res_model: "mrp.production",
                res_id: this.order.production_id,
                views: [[false, "form"]],
            });
        } else if (id === "move") {
            const places = await this.shopFloor.call("places", [this.order.id]).catch(() => null);
            const others = places?.filter((one) => one.id !== this.order.workcenter.id && !one.blocked);
            this.open(others ? "move" : "offline", others);
        } else {
            this.open(id);
        }
    }

    async block() {
        this.state.reasons ||= await this.shopFloor.call("reasons").catch(() => null);
        if (this.state.reasons) {
            this.open("block");
        }
    }
}
