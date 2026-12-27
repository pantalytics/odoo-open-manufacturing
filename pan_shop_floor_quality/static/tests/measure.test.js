import { describe, expect, test } from "@odoo/hoot";
import { TapQueue } from "@pan_shop_floor/core/queue";
import { typedBefore } from "@pan_shop_floor_quality/measure";

describe.current.tags("headless");

function setup() {
    const map = new Map();
    const storage = {
        get length() {
            return map.size;
        },
        key: (at) => [...map.keys()][at],
        getItem: (key) => map.get(key) ?? null,
        setItem: (key, value) => map.set(key, value),
        removeItem: (key) => map.delete(key),
    };
    const sent = [];
    const options = [{ key: "correct_measure" }, { key: "confirm_measure" }];
    const send = async (ops) => {
        sent.push(...ops);
        const results = ops.map(({ uid, yes }) =>
            yes?.includes("confirm_measure") ? { uid, ok: true } : { uid, ok: false, code: "ask", message: "?", options }
        );
        return { results, workorders: [] };
    };
    const queue = new TapQueue({ storage, database: "x", userId: 7, userName: "x", send, onAnswer() {}, onChange() {} });
    return { queue, sent, map };
}

test("Correct Measure sends nothing", async () => {
    const { queue, sent, map } = setup();
    await queue.push("step", 1, { step: 2, measure: 20 });
    expect(typedBefore(queue.problems, 2).state.value).toBe(20);
    expect(typedBefore(queue.problems, 3).state.value).toBe(null);
    await queue.answer(queue.problems[0], "correct_measure");
    expect(sent.length).toBe(1);
    expect(queue.problems.length).toBe(0);
    expect(map.size).toBe(0);
});

test("Confirm Measure sends the same measure, with its picture", async () => {
    const { queue, sent } = setup();
    await queue.push("step", 1, { step: 2, measure: 20, picture: "abc" });
    await queue.answer(queue.problems[0], "confirm_measure");
    expect(sent[1]).toMatchObject({ measure: 20, picture: "abc", yes: ["confirm_measure"] });
    expect(queue.problems.length).toBe(0);
});
