import { describe, expect, test } from "@odoo/hoot";
import { printLabel } from "@pan_quality/print_label";

describe.current.tags("headless");

const action = { params: { report: "report", wizard_id: 5, shown: [7, "ask"] } };

function setup(print) {
    const doActionButton = async ({ name, resId, buttonContext }) =>
        expect.step(`${name} ${resId} ${buttonContext.pan_shown}`);
    return { services: { action: { doAction: print, doActionButton } } };
}

test("passed after it was printed", async () => {
    const env = setup(async (report) => expect.step(report));
    await printLabel(env, action);
    expect.verifySteps(["report", "action_pass 5 7,ask"]);
});

test("not printed is not passed", async () => {
    const env = setup(() => Promise.reject(new Error("no paper")));
    await expect(printLabel(env, action)).rejects.toThrow("no paper");
    expect.verifySteps([]);
});
