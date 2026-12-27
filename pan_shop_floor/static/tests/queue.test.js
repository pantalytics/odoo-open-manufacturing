import { describe, expect, test } from "@odoo/hoot";
import { mockDate } from "@odoo/hoot-mock";
import { ConnectionLostError } from "@web/core/network/rpc";
import { makeUid, TapQueue } from "@pan_shop_floor/core/queue";
import { readScreen } from "@pan_shop_floor/app/app";
import { isAvailable, missing, withWaiting } from "@pan_shop_floor/core/overlay";

describe.current.tags("headless");

/** A device's storage, and a server that can be away or refuse. */
class Store {
    constructor() {
        this.map = new Map();
        this.full = false;
    }
    get length() {
        return this.map.size;
    }
    key(index) {
        return [...this.map.keys()][index];
    }
    getItem(key) {
        return this.map.get(key) ?? null;
    }
    setItem(key, value) {
        if (this.full) {
            throw new Error("QuotaExceededError");
        }
        this.map.set(key, value);
    }
    removeItem(key) {
        this.map.delete(key);
    }
}

function setup({ storage = new Store(), userId = 7 } = {}) {
    const server = { mode: "ok", sent: [], booked: new Set() };
    const queue = new TapQueue({
        storage,
        database: "d",
        userId,
        userName: `User ${userId}`,
        send: async (ops) => {
            server.sent.push(ops);
            if (server.mode === "away") {
                throw new ConnectionLostError("/x");
            }
            const results = ops.map((op) => {
                if (server.mode === "ask" && !op.yes) {
                    return { uid: op.uid, ok: false, code: "ask", message: "Sure?", options: [{ key: "less", label: "Yes" }] };
                }
                if (server.mode === "refuse") {
                    return { uid: op.uid, ok: false, code: "changed", message: "No" };
                }
                server.booked.add(op.uid);
                return { uid: op.uid, ok: true };
            });
            if (server.mode === "lost") {
                throw new ConnectionLostError("/x"); // booked, but the answer never came
            }
            return { results, workorders: [] };
        },
    });
    return { queue, server, storage };
}

test("numbers are unique and sort by moment", () => {
    // All in one millisecond. A moment of today has as many digits as any until 2059.
    const now = Date.now();
    const uids = Array.from({ length: 500 }, () => makeUid(now));
    expect(new Set(uids).size).toBe(500);
    expect([...uids].sort()).toEqual(uids);
});

test("without network a tap waits on the device, and is booked once", async () => {
    const { queue, server, storage } = setup();
    server.mode = "lost";
    await queue.push("done", 1, { qty: 5 });
    expect(queue.offline).toBe(true);
    expect(queue.entries.length).toBe(1);
    // The page closes here. Another one opens, on the same device.
    const next = setup({ storage });
    expect(next.queue.entries.length).toBe(1);
    await next.queue.flush();
    expect(next.server.sent[0][0].uid).toBe(server.sent[0][0].uid);
    expect(storage.length).toBe(0);
    clearTimeout(queue.timer);
});

test("order is kept, and the time of the tap goes along", async () => {
    mockDate("2026-01-01 10:00:00");
    const { queue, server } = setup();
    server.mode = "away";
    await queue.push("start", 1);
    mockDate("2026-01-01 10:10:00");
    await queue.push("pause", 1);
    server.mode = "ok";
    await queue.flush();
    const last = server.sent.at(-1);
    expect(last.map((op) => op.kind)).toEqual(["start", "pause"]);
    expect(last[0].age).toBeWithin(599, 620);
    expect(last[1].age).toBeLessThan(20);
});

test("ten taps on one button are one", async () => {
    const { queue, server } = setup();
    server.mode = "away";
    for (let tap = 0; tap < 10; tap++) {
        queue.push("done", 1, { qty: 5 });
    }
    queue.push("step", 1, { step: 1 });
    queue.push("step", 1, { step: 2 });
    await queue.flush();
    expect(queue.entries.map((entry) => entry.kind)).toEqual(["done", "step", "step"]);
    clearTimeout(queue.timer);
});

/** What waits after these taps without network: [kind, values, at, operator]. */
async function waiting(...taps) {
    const { queue, server } = setup();
    server.mode = "away";
    for (const [kind, values = {}, at = 1000, operator = null] of taps) {
        queue.push(kind, 1, values, { at, operator });
    }
    await queue.flush();
    clearTimeout(queue.timer);
    return queue.entries.map((entry) => entry.kind);
}

test("only the same tap right after it is the same tap", async () => {
    expect(await waiting(["start"], ["pause"], ["start"])).toEqual(["start", "pause", "start"]);
    expect(await waiting(["amount", { qty: 2 }], ["amount", { qty: 3 }])).toEqual(["amount", "amount"]);
    expect(await waiting(["start", {}, 1, "ann"], ["start", {}, 1, "bob"])).toEqual(["start", "start"]);
    expect(await waiting(["start"], ["start", {}, 9000])).toEqual(["start"]);
    // Twice the same scrap: a finger that hit twice, or half a minute later another piece.
    const scrap = { product: 1, qty: 1 };
    expect(await waiting(["scrap", scrap, 1000], ["scrap", scrap, 1300])).toEqual(["scrap"]);
    expect(await waiting(["scrap", scrap, 1000], ["scrap", scrap, 31000])).toEqual(["scrap", "scrap"]);
});

test("a refused tap stays until it is read, and does not hold up the next", async () => {
    const { queue, server, storage } = setup();
    server.mode = "refuse";
    await queue.push("done", 1, { qty: 5 });
    expect(queue.problems[0].problem.message).toBe("No");
    server.mode = "ok";
    await queue.push("start", 2);
    expect(queue.entries.length).toBe(0);
    expect(setup({ storage }).queue.problems.length).toBe(1);
    queue.dismiss(queue.problems[0]);
    expect(storage.length).toBe(0);
});

test("yes to a question sends the same tap with that yes", async () => {
    const { queue, server } = setup();
    server.mode = "ask";
    await queue.push("done", 1, { qty: 5 }, { operator: "pass" });
    expect(server.booked.size).toBe(0);
    await queue.answer(queue.problems[0], "less");
    expect(server.sent.at(-1)[0]).toMatchObject({ kind: "done", qty: 5, yes: ["less"], operator: "pass" });
    expect(server.booked.size).toBe(1);
    expect(queue.problems.length).toBe(0);
});

test("taps of somebody else on this device are shown and never sent", async () => {
    const { queue, server, storage } = setup();
    server.mode = "away";
    await queue.push("start", 1);
    clearTimeout(queue.timer);
    const other = setup({ storage, userId: 8 });
    await other.queue.push("start", 2);
    expect(other.queue.others.length).toBe(1);
    expect(other.server.sent.flat().map((op) => op.workorder)).toEqual([2]);
    expect(storage.length).toBe(1);
});

test("a full device is said, and the tap still goes out", async () => {
    const { queue, server, storage } = setup();
    storage.full = true;
    server.mode = "away";
    await queue.push("start", 1);
    expect(queue.unsafe).toBe(true);
    server.mode = "ok";
    await queue.flush();
    expect(server.booked.size).toBe(1);
    expect(queue.unsafe).toBe(false);
});

const order = {
    mine: false,
    made: 0,
    is_last: true,
    tracking: "none",
    lots: [],
    steps: [{ id: 1, blocks: true, state: "none" }],
    components: [{ id: 5, tracking: "lot", needed: 2, used: 0, lots: [{ name: "A", qty: 9, picked: false }] }],
};
const tap = (kind, values) => ({ kind, values });

test("what waits is on the screen, marked as waiting", () => {
    const view = withWaiting(order, [
        tap("start", {}),
        tap("step", { step: 1, result: "pass" }),
        tap("component", { move: 5, lot: "A", qty: 2 }),
    ]);
    expect(view.mine).toBe(true);
    expect(view.waiting.start).toBe(true);
    expect(view.steps[0].state).toBe("none");
    expect(view.steps[0].waiting).toBe(true);
    expect(view.components[0].used).toBe(2);
    expect(order.components[0].used).toBe(0);
});

test("Done says what is still missing, one after another", () => {
    expect(missing(withWaiting(order, [])).what).toBe("step");
    const step = tap("step", { step: 1 });
    expect(missing(withWaiting(order, [step])).what).toBe("component");
    const lot = tap("component", { move: 5, lot: "A", qty: 2 });
    expect(missing(withWaiting(order, [step, lot]))).toBe(null);
    const half = tap("component", { move: 5, lot: "A", qty: 1 });
    expect(missing(withWaiting(order, [step, half])).what).toBe("component");
    expect(missing(withWaiting(order, [step, half]), new Set([5]))).toBe(null); // the server asks
    expect(missing(withWaiting({ ...order, tracking: "lot" }, [step, lot])).what).toBe("lot");
});

test("adding the same twice is two, a finger that hits twice is one", async () => {
    const { queue, server } = setup();
    server.mode = "away";
    for (const kind of ["add_component", "add_byproduct", "add_workorder", "note"]) {
        queue.push(kind, 3, { product: 1, qty: 2 }, { at: 1000 });
        queue.push(kind, 3, { product: 1, qty: 2 }, { at: 1500 });
        queue.push(kind, 3, { product: 1, qty: 2 }, { at: 9000 });
    }
    expect(queue.entries).toHaveLength(8);
});

test("the taps on an order as a whole are not those of a work order", () => {
    const { queue } = setup();
    queue.push("close", "mo-3", { qty: 2 });
    expect(queue.of("mo-3")).toHaveLength(1);
    expect(queue.of(3)).toHaveLength(0);
});

test("a by-product that waits, and which screen an address is", () => {
    const view = withWaiting({ ...order, byproducts: [{ id: 8, qty: 1 }] }, [tap("byproduct", { move: 8, qty: 4 })]);
    expect(view.byproducts[0]).toEqual({ id: 8, qty: 4, waiting: true });
    expect(readScreen("order-mo-12")).toEqual({ screen: "order", id: "mo-12" });
    expect(readScreen("order-12")).toEqual({ screen: "order", id: 12 });
    expect(readScreen("center-4")).toEqual({ screen: "center", id: 4 });
    expect(readScreen("all")).toEqual({ screen: "all", id: "all" });
    expect(readScreen("order-mo-x")).toEqual({ screen: "home", id: 0 });
    expect(readScreen("")).toEqual({ screen: "home", id: 0 });
});

test("components that are there, or that are not needed", () => {
    expect(isAvailable({ available: false })).toBe(true);
    expect(isAvailable({ available: { state: "available" } })).toBe(true);
    expect(isAvailable({ available: { state: "expected", date: "2026-01-01" } })).toBe(false);
    expect(isAvailable({ available: { state: "missing" } })).toBe(false);
});
