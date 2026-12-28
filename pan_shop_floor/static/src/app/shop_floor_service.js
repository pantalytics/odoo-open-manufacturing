import { reactive } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { ConnectionAbortedError, rpc } from "@web/core/network/rpc";
import { _t } from "@web/core/l10n/translation";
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

        /** The server says that this pass is over: another PIN, signed out elsewhere, or a day later. */
        function forget({ signed_out }, pass) {
            if (signed_out) {
                state.operators = state.operators.filter((one) => one.pass !== pass);
                service.choose(state.operatorId);
            }
        }

        /** Tell the server which passes are over; without network the next time. */
        async function endPasses() {
            for (const pass of read("ended", [])) {
                try {
                    await callServer("sign_out", [pass]);
                } catch {
                    return;
                }
                write(
                    "ended",
                    read("ended", []).filter((one) => one !== pass)
                );
            }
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
                const pass = service.pass;
                const order = await callServer("workorder", [id, pass]);
                if (before !== answers) {
                    return service.loadOrder(id);
                }
                forget(order, pass);
                remember(order);
                return order;
            },
            /** Of a work center, or with "all" every open order. */
            readList(id, search = "", available = false) {
                const of = id === "all" ? [] : [id];
                return callServer(id === "all" ? "all_orders" : "orders", [...of, service.pass, search, available]);
            },
            async loadList(id) {
                const pass = service.pass;
                const list = await service.readList(id);
                forget(list, pass);
                lists.set(id, list);
                state.tick++;
                return list;
            },
            async loadHome() {
                const pass = service.pass;
                const home = await callServer("home", [pass]);
                forget(home, pass);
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
            /** The orders on which somebody's time runs, also when there is no network. */
            async clocks(person) {
                try {
                    await queue.flush();
                    return await callServer("clocks", [person.pass]);
                } catch {
                    return [...orders.keys()]
                        .map((one) => service.order(one))
                        .filter((one) => one && !one.gone && one.mine && one.operator?.id === person.id)
                        .map((one) => ({ id: one.id, name: one.name, order: one.order }));
                }
            },
            pauseFor(person, clocks) {
                for (const one of clocks) {
                    const label = [one.order, one.name, _t("Pause")].join(" · ");
                    queue.push("pause", one.id, {}, { label, operator: person.pass });
                }
            },
            async signOut(id) {
                const pass = state.operators.find((one) => one.id === id)?.pass;
                if (pass) {
                    write("ended", [...read("ended", []), pass]);
                }
                state.operators = state.operators.filter((one) => one.id !== id);
                service.choose(state.operatorId === id ? null : state.operatorId);
                await queue.flush();
                await endPasses();
            },
            read,
            write,
        };
        browser.addEventListener("online", async () => {
            await queue.flush();
            await endPasses();
        });
        if (read("ended", []).length) {
            endPasses();
        }
        if (queue.entries.length) {
            queue.flush();
        }
        return service;
    },
};

registry.category("services").add("pan_shop_floor", shopFloorService);
