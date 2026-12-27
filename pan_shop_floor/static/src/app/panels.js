import { Component, onMounted, onWillUnmount, useRef, useState } from "@odoo/owl";
import { localization } from "@web/core/l10n/localization";
import { _t } from "@web/core/l10n/translation";
import { formatFloat } from "@web/core/utils/numbers";
import { useService } from "@web/core/utils/hooks";
import { readPicture } from "../core/picture";

/** 2.5 and not 2.500000, as people here write it. */
export function amount(value, digits = 6) {
    return formatFloat(value || 0, { digits: [16, digits], trailingZeros: false });
}

// A second tap of the finger that opened a panel is not a tap next to it.
const SETTLE = 500;
// Nor one on the button that comes under it.
const DOUBLE = 350;

/** What a panel is on: dark behind it, a title, a way out. */
export class Panel extends Component {
    static template = "pan_shop_floor.Panel";
    static props = { title: String, close: Function, slots: Object, danger: { type: Boolean, optional: true } };

    setup() {
        this.opened = Date.now();
        this.state = useState({ ready: false });
        const ready = setTimeout(() => (this.state.ready = true), DOUBLE);
        onWillUnmount(() => clearTimeout(ready));
        const key = (ev) => ev.key === "Escape" && this.props.close();
        onMounted(() => document.addEventListener("keydown", key));
        onWillUnmount(() => document.removeEventListener("keydown", key));
    }

    beside() {
        if (Date.now() - this.opened > SETTLE) {
            this.props.close();
        }
    }
}

/** Large keys. The first key replaces what was filled in. */
export class Numpad extends Component {
    static template = "pan_shop_floor.Numpad";
    static props = {
        value: { optional: true },
        unit: { type: String, optional: true },
        minus: { type: Boolean, optional: true },
        digits: { type: Number, optional: true },
        onChange: Function,
    };

    setup() {
        const { value } = this.props;
        this.state = useState({ text: typeof value === "number" ? String(value) : "", fresh: true });
        this.point = localization.decimalPoint || ".";
        this.keys = ["7", "8", "9", "4", "5", "6", "1", "2", "3", this.props.minus ? "-" : "Backspace", "0", "."];
        const key = (ev) => {
            if (ev.target.closest?.("input, textarea")) {
                return;
            }
            const pressed = ev.key === "," ? "." : ev.key;
            if (pressed === "Backspace" || (pressed.length === 1 && this.keys.includes(pressed))) {
                ev.preventDefault();
                this.press(pressed);
            }
        };
        onMounted(() => document.addEventListener("keydown", key));
        onWillUnmount(() => document.removeEventListener("keydown", key));
    }

    get shown() {
        return this.state.text.replace(".", this.point);
    }

    press(key) {
        let text = this.state.fresh && !["-", "Backspace"].includes(key) ? "" : this.state.text;
        if (key === "Backspace") {
            text = this.state.fresh ? "" : text.slice(0, -1);
        } else if (key === "-") {
            text = text.startsWith("-") ? text.slice(1) : `-${text}`;
        } else if (key !== "." || !text.includes(".")) {
            text += key;
        }
        const decimals = text.split(".")[1]?.length || 0;
        if (decimals > (this.props.digits ?? 6) || text.length > 14) {
            return;
        }
        Object.assign(this.state, { text, fresh: false });
        const number = /\d/.test(text) ? Number(text) : null;
        this.props.onChange(Number.isFinite(number) ? number : null);
    }
}

export class PictureButton extends Component {
    static template = "pan_shop_floor.PictureButton";
    static props = { picture: { type: String, optional: true }, onPicture: Function, primary: { type: Boolean, optional: true } };

    setup() {
        this.state = useState({ busy: false, wrong: false });
    }

    async take(ev) {
        const file = ev.target.files[0];
        ev.target.value = "";
        if (!file) {
            return;
        }
        Object.assign(this.state, { busy: true, wrong: false });
        try {
            this.props.onPicture(await readPicture(file));
        } catch {
            this.state.wrong = true;
        }
        this.state.busy = false;
    }
}

/** How much was made and how much failed, and what happens with what failed. */
export class DonePanel extends Component {
    static template = "pan_shop_floor.DonePanel";
    static components = { Panel, Numpad };
    static props = {
        asked: Number,
        value: Number,
        unit: String,
        digits: Number,
        lots: Array,
        alerts: Boolean,
        onDone: Function,
        close: Function,
    };

    setup() {
        this.amount = amount;
        this.state = useState({ on: "made", made: this.props.value, failed: 0, to: "scrap", lots: [], touched: false });
    }

    set(value) {
        this.state[this.state.on] = value;
        if (this.state.on === "made") {
            this.state.touched = true;
        } else if (!this.state.touched) {
            const { digits, value: all } = this.props;
            this.state.made = Number(Math.max(all - (value || 0), 0).toFixed(digits));
        }
    }

    toggle(name) {
        const { lots } = this.state;
        this.state.lots = lots.includes(name) ? lots.filter((one) => one !== name) : [...lots, name];
    }

    get ready() {
        const { made, failed, lots } = this.state;
        return made !== null && (!failed || !this.props.lots.length || lots.length === failed);
    }

    done() {
        const { made, failed, to, lots } = this.state;
        this.props.onDone(failed ? { qty: made, failed, failed_to: to, failed_lots: lots } : { qty: made });
    }
}

export class AmountPanel extends Component {
    static template = "pan_shop_floor.AmountPanel";
    static components = { Panel, Numpad };
    static props = {
        title: String,
        text: { type: String, optional: true },
        value: { optional: true },
        unit: String,
        digits: Number,
        button: String,
        onDone: Function,
        close: Function,
    };

    setup() {
        this.state = useState({ value: this.props.value ?? null });
    }
}

/** A lot or serial number: scanned, chosen or typed, with an amount when it is a component. */
export class LotPanel extends Component {
    static template = "pan_shop_floor.LotPanel";
    static components = { Panel, Numpad };
    static props = {
        title: String,
        lots: { type: Array, optional: true },
        value: { optional: true },
        unit: { type: String, optional: true },
        digits: { type: Number, optional: true },
        serial: { type: Boolean, optional: true },
        generate: { type: Function, optional: true },
        onDone: Function,
        close: Function,
    };

    setup() {
        this.shopFloor = useService("pan_shop_floor");
        const lots = this.props.lots || [];
        this.amount = amount;
        this.state = useState({ name: lots.find((lot) => !lot.picked)?.name || "", value: this.props.value ?? null });
        const scanned = (ev) => (this.state.name = ev.detail.barcode);
        onMounted(() => this.shopFloor.barcode.addEventListener("barcode_scanned", scanned));
        onWillUnmount(() => this.shopFloor.barcode.removeEventListener("barcode_scanned", scanned));
    }

    get withAmount() {
        return this.props.value !== undefined && !this.props.serial;
    }

    get ready() {
        return this.state.name.trim() && (!this.withAmount || this.state.value !== null);
    }

    choose(lot) {
        this.state.name = lot.name;
    }
}

export class ChoicePanel extends Component {
    static template = "pan_shop_floor.ChoicePanel";
    static components = { Panel };
    static props = { title: String, choices: Array, onChoose: Function, close: Function };
}

export class AlertPanel extends Component {
    static template = "pan_shop_floor.AlertPanel";
    static components = { Panel, PictureButton };
    static props = { onDone: Function, close: Function };

    setup() {
        this.state = useState({ title: "", picture: "" });
        this.input = useRef("title");
        onMounted(() => this.input.el.focus());
    }
}

/** Badge, or name and PIN; and who is signed in here already. */
export class OperatorPanel extends Component {
    static template = "pan_shop_floor.OperatorPanel";
    static components = { Panel };
    static props = { workcenterId: { type: Number, optional: true }, close: Function };

    setup() {
        this.shopFloor = useService("pan_shop_floor");
        this.signedIn = useState(this.shopFloor.state);
        this.state = useState({ people: null, chosen: null, pin: "", message: "", busy: false, search: "", leaving: null, manager: false });
        const scanned = (ev) => this.signIn({ badge: ev.detail.barcode });
        const key = (ev) => {
            if (this.state.chosen && /^\d$/.test(ev.key)) {
                this.press(ev.key);
            } else if (this.state.chosen && ev.key === "Backspace") {
                this.press("");
            }
        };
        onMounted(async () => {
            this.shopFloor.barcode.addEventListener("barcode_scanned", scanned);
            document.addEventListener("keydown", key);
            try {
                [this.state.people, this.state.manager] = await Promise.all([
                    this.shopFloor.call("operators", [this.props.workcenterId || null]),
                    this.shopFloor.call("can_set_pin"),
                ]);
            } catch {
                this.state.people = [];
                this.state.message = _t("No network");
            }
        });
        onWillUnmount(() => {
            this.shopFloor.barcode.removeEventListener("barcode_scanned", scanned);
            document.removeEventListener("keydown", key);
        });
    }

    get people() {
        const search = this.state.search.trim().toLowerCase();
        return (this.state.people || []).filter((one) => one.name.toLowerCase().includes(search));
    }

    choose(person) {
        Object.assign(this.state, { chosen: person, pin: "", message: "" });
    }

    press(key) {
        this.state.message = "";
        this.state.pin = key ? (this.state.pin + key).slice(0, 20) : this.state.pin.slice(0, -1);
    }

    switchTo(person) {
        this.shopFloor.choose(person.id);
        this.props.close();
    }

    async leave(person) {
        const clocks = await this.shopFloor.clocks(person);
        if (clocks.length) {
            this.state.leaving = { person, clocks };
        } else {
            this.shopFloor.signOut(person.id);
        }
    }

    signOut(pause) {
        const { person, clocks } = this.state.leaving;
        if (pause) {
            this.shopFloor.pauseFor(person, clocks);
        }
        this.state.leaving = null;
        this.shopFloor.signOut(person.id);
    }

    /** Sign in; or, for a manager at somebody without one, give a first PIN. */
    async confirm() {
        const { chosen, pin } = this.state;
        if (chosen.pin) {
            return this.signIn({ id: chosen.id, pin });
        }
        this.state.busy = true;
        try {
            const answer = await this.shopFloor.call("set_pin", [chosen.id, pin]);
            Object.assign(this.state, { message: answer.message || "", pin: "" });
            if (answer.ok) {
                chosen.pin = true;
                this.state.chosen = null;
            }
        } catch (error) {
            this.state.message = error.data?.message || _t("No network");
        }
        this.state.busy = false;
    }

    async signIn({ badge = null, id = null, pin = null }) {
        if (this.state.busy) {
            return;
        }
        this.state.busy = true;
        try {
            const answer = await this.shopFloor.call("sign_in", [badge, id, pin]);
            if (answer.ok) {
                this.shopFloor.signIn(answer);
                this.props.close();
                return;
            }
            Object.assign(this.state, { message: answer.message, pin: "" });
        } catch {
            this.state.message = _t("No network");
        }
        this.state.busy = false;
    }
}
