import { Component, onWillStart, onWillUnmount, useState, useSubEnv } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useBus, useService } from "@web/core/utils/hooks";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";
import { Center, Home } from "./home";
import { Order } from "./order";
import { OperatorPanel } from "./panels";
import { Status } from "./status";

const EVERY = 15000;

/** Which screen, from its name in the address: a reload keeps it. */
export function readScreen(name) {
    if (name === "all") {
        return { screen: "all", id: "all" };
    }
    const [, screen, id] = /^(center|order)-((?:mo-)?\d+)$/.exec(name || "") || [];
    if (!screen || (screen === "center" && isNaN(id))) {
        return { screen: "home", id: 0 };
    }
    return { screen, id: isNaN(id) ? id : Number(id) };
}

export class ShopFloorApp extends Component {
    static template = "pan_shop_floor.App";
    static components = { Center, Home, Order, OperatorPanel, Status };
    static props = { ...standardActionServiceProps };
    static path = "shop-floor";
    static target = "fullscreen";

    setup() {
        this.shopFloor = useService("pan_shop_floor");
        this.action = useService("action");
        this.live = useState(this.shopFloor.state);
        const name = this.props.action.params?.screen || this.shopFloor.read("screen", "");
        this.state = useState({ ...readScreen(name), operators: false, failed: false });
        this.trail = []; // the screens to go back to
        onWillStart(() => this.load());
        const timer = setInterval(() => this.load(), EVERY);
        const back = () => document.visibilityState === "visible" && this.load();
        document.addEventListener("visibilitychange", back);
        useSubEnv({ signInFirst: () => (this.state.operators = true) });
        useBus(this.shopFloor.barcode, "barcode_scanned", (ev) => this.scanned(ev.detail.barcode));
        onWillUnmount(() => {
            clearInterval(timer);
            document.removeEventListener("visibilitychange", back);
        });
    }

    get data() {
        this.live.tick;
        const { screen, id } = this.state;
        return screen === "order" ? this.shopFloor.order(id) : this.shopFloor.list(id || "home");
    }

    get title() {
        const { screen } = this.state;
        if (screen === "all") {
            return _t("All Orders");
        }
        if (!this.data || this.data.gone || screen === "home") {
            return _t("Shop Floor");
        }
        return this.data.workcenter.name;
    }

    get centerId() {
        return this.data?.workcenter?.id || undefined;
    }

    async load() {
        const { screen, id } = this.state;
        const loads = { home: "loadHome", all: "loadList", center: "loadList", order: "loadOrder" };
        try {
            await this.shopFloor[loads[screen]](id);
            this.state.failed = false;
        } catch (error) {
            this.state.failed = error.data?.message || _t("No network");
        }
    }

    open(screen, id = 0, isBack = false) {
        if (screen === "home") {
            this.trail = [];
        } else if (!isBack) {
            this.trail.push([this.state.screen, this.state.id]);
        }
        Object.assign(this.state, { screen, id, failed: false });
        const name = { home: "", all: "all" }[screen] ?? `${screen}-${id}`;
        // The tablet comes back to its work center.
        this.shopFloor.write("screen", screen === "order" ? this.shopFloor.read("screen", "") : name);
        this.props.updateActionState?.({ screen: name });
        return this.load();
    }

    back() {
        const last = this.trail.pop();
        if (last) {
            return this.open(...last, true);
        }
        if (this.state.screen === "order" && this.data?.workcenter) {
            return this.data.by_order ? this.open("all", "all", true) : this.open("center", this.centerId, true);
        }
        return this.open("home");
    }

    leave() {
        this.action.doAction("mrp.mrp_production_action", { clearBreadcrumbs: true });
    }

    async scanned(code) {
        if (this.state.operators || !this.data) {
            return;
        }
        if (this.state.screen !== "order" && (await this.find(code))) {
            return;
        }
        if (!this.data.sign_in) {
            return;
        }
        // Not something of this order: then it can be a badge.
        if (this.state.screen === "order" && this.data.components?.some((one) => one.barcode === code)) {
            return;
        }
        if (!this.shopFloor.operator || this.state.screen !== "order") {
            const answer = await this.shopFloor.call("sign_in", [code]).catch(() => null);
            if (answer?.ok) {
                this.shopFloor.signIn(answer);
                this.load();
            }
        }
    }

    /** The order on a paper: open it, at this work center when it is there. */
    async find(code) {
        let id;
        if (this.state.screen === "center") {
            const { orders } = await this.shopFloor.readList(this.state.id, code).catch(() => ({}));
            id = orders?.length === 1 && orders[0].id;
        }
        id ||= await this.shopFloor.call("look_up", [code]).catch(() => false);
        if (!id) {
            return false;
        }
        this.open("order", id);
        return true;
    }

    closeOperators() {
        this.state.operators = false;
        if (this.shopFloor.operator) {
            // "Sign in first" is done now.
            this.shopFloor.queue.problems
                .filter((entry) => entry.problem.code === "operator")
                .forEach((entry) => this.shopFloor.queue.dismiss(entry));
        }
        this.load();
    }
}

registry.category("actions").add("pan_shop_floor.app", ShopFloorApp);
