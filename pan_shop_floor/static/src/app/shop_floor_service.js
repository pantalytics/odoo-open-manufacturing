import { reactive } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { ConnectionAbortedError, rpc } from "@web/core/network/rpc";
import { registry } from "@web/core/registry";
import { user } from "@web/core/user";
import { session } from "@web/session";
import { TapQueue } from "../core/queue";
import { withWaiting } from "../core/overlay";

// A factory has dead spots where a request neither arrives nor fails.
const PATIENCE = 20000;

/** One call to the server, given up when no answer comes. */
export function callServer(method, args = [], patience = PATIENCE) {
    const url = `/web/dataset/call_kw/pan.shop.floor/${method}`;
    const params = { model: "pan.shop.floor", method, args, kwargs: { context: user.context } };
    const request = rpc(url, params, { silent: true });
    let timer;
    const late = new Promise((resolve, reject) => {
        timer = browser.setTimeout(() => {
            reject(new ConnectionAbortedError("timeout"));
            request.abort(false);
        }, patience);
    });
    return Promise.race([request, late]).finally(() => browser.clearTimeout(timer));
}

/** Lives as long as the browser tab: taps that wait are sent from any screen of Odoo. */
export const shopFloorService = {
    dependencies: ["barcode"],
    start(env, { barcode }) {
        const storage = browser.localStorage;
        const own = `pan_shop_floor.${session.db}.${user.userId}.`;
        const read = (name, otherwise) => {
            try {
                return JSON.parse(storage.getItem(own + name)) ?? otherwise;
            } catch {
                return otherwise;
            }
        };
        const write = (name, value) => {
            try {
                storage.setItem(own + name, JSON.stringify(value));
            } catch {
                // Full: it is remembered until the page closes.
            }
        };
        const state = reactive({
            tick: 0, // changes with everything that waits or was answered
            operators: read("operators", []),
            operatorId: read("operator", null),
        });
        const orders = new Map(); // the last the server said of each work order
        const lists = new Map();
        let answers = 0;

        const queue = new TapQueue({
            storage,
            database: session.db,
            userId: user.userId,
            userName: user.name,
            send: (ops) => callServer("run", [ops]),
            onAnswer: ({ workorders }) => {
                answers++;
                workorders.forEach((order) => remember(order));
            },
            onChange: () => state.tick++,
        });

        function remember(order) {
            orders.set(order.id, { ...order, read: Date.now() });
            state.tick++;
        }

        const service = {
            state,
            queue,
            barcode: barcode.bus,
            get operator() {
                return state.operators.find((one) => one.id === state.operatorId) || null;
            },
            get pass() {
                return service.operator?.pass || null;
            },
            /** A work order as the operator left it, or nothing when it was not read yet. */
            order(id) {
                const order = orders.get(id);
                return order && !order.gone ? withWaiting(order, queue.of(id)) : order;
            },
            list: (id) => lists.get(id),
            /** An answer that was on its way while a tap was booked is older than that tap: ask again. */
            async loadOrder(id) {
                const before = answers;
                const order = await callServer("workorder", [id, service.pass]);
                if (before !== answers) {
                    return service.loadOrder(id);
                }
                remember(order);
                return order;
            },
            async loadList(id) {
                const list = await callServer("orders", [id, service.pass]);
                lists.set(id, list);
                state.tick++;
                return list;
            },
            async loadHome() {
                const home = await callServer("home", [service.pass]);
                lists.set("home", home);
                state.tick++;
                return home;
            },
            call: callServer,
            tap(kind, order, values, label) {
                return queue.push(kind, order.id, values, {
                    label: [order.order, order.name, label].filter(Boolean).join(" · "),
                    operator: service.pass,
                });
            },
            signIn({ operator, pass }) {
                state.operators = [...state.operators.filter((one) => one.id !== operator.id), { ...operator, pass }];
                service.choose(operator.id);
            },
            choose(id) {
                state.operatorId = id;
                write("operators", state.operators);
                write("operator", id);
            },
            signOut(id) {
                state.operators = state.operators.filter((one) => one.id !== id);
                service.choose(state.operatorId === id ? null : state.operatorId);
            },
            read,
            write,
        };
        browser.addEventListener("online", () => queue.entries.length && queue.flush());
        if (queue.entries.length) {
            queue.flush();
        }
        return service;
    },
};

registry.category("services").add("pan_shop_floor", shopFloorService);
