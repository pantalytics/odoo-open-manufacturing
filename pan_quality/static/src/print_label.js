import { registry } from "@web/core/registry";

/** Print, and only then the check is passed: a download that fails leaves it open. */
export async function printLabel(env, { params }) {
    const { action } = env.services;
    await action.doAction(params.report);
    const resModel = "pan.quality.check.wizard";
    await action.doActionButton({ type: "object", name: "action_pass", resModel, resId: params.wizard_id });
}

registry.category("actions").add("pan_quality_print_label", printLabel);
