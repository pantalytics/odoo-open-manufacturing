/**
 * A work order as the operator left it: what the server said, with the taps that wait on top. Everything that waits is
 * marked, so that the screen never shows it as booked.
 */
export function withWaiting(order, entries) {
    const view = {
        ...order,
        steps: order.steps.map((step) => ({ ...step })),
        components: order.components.map((one) => ({ ...one, lots: one.lots.map((lot) => ({ ...lot })) })),
        byproducts: (order.byproducts || []).map((one) => ({ ...one })),
        lots: [...order.lots],
        waiting: {},
    };
    for (const { kind, values } of entries) {
        view.waiting[kind] = true;
        const step = view.steps.find((one) => one.id === values.step);
        const component = view.components.find((one) => one.id === values.move);
        if (kind === "pause" && values.whose) {
            continue;
        } else if (["start", "pause", "undo_start"].includes(kind)) {
            view.mine = kind === "start";
            view.undo = 0;
        } else if (kind === "amount" || kind === "done") {
            view.made = values.qty;
        } else if (step && ["step", "again", "location"].includes(kind)) {
            step.waiting = true;
        } else if (kind === "byproduct") {
            const one = view.byproducts.find((one) => one.id === values.move);
            Object.assign(one || {}, { qty: values.qty, waiting: true });
        } else if (kind === "component" && component) {
            component.waiting = true;
            if (component.tracking === "none") {
                component.used = values.qty;
            } else {
                const lot = component.lots.find((one) => one.name === values.lot);
                if (lot) {
                    Object.assign(lot, { qty: values.qty, picked: true });
                } else {
                    component.lots.push({ name: values.lot, qty: values.qty, picked: true });
                }
                component.used = component.lots.reduce((sum, one) => sum + (one.picked ? one.qty : 0), 0);
            }
        } else if (kind === "lot" && values.name) {
            const others = view.tracking === "serial" ? view.lots.filter((name) => name !== values.name) : [];
            view.lots = values.remove ? others : [...others, values.name];
        }
    }
    return view;
}

/** The step to do now: the first that holds the work order back and is not answered yet on this device. */
export function nextStep(view) {
    return view.steps.find((step) => step.blocks && !step.waiting);
}

/** Whether there is nothing to wait for: the components are there, or none is needed. */
export function isAvailable(card) {
    return !card.available || card.available.state === "available";
}

/** What is still needed before Done, in the order the operator does it. */
export function missing(view, asked = new Set()) {
    const step = nextStep(view);
    if (step) {
        return { what: "step", step };
    }
    const component = view.components.find(
        (one) =>
            one.tracking !== "none" &&
            one.needed > one.used &&
            !one.done &&
            !asked.has(one.id) // the second time the server asks whether less was used
    );
    if (component) {
        return { what: "component", component };
    }
    if (view.is_last && view.tracking !== "none" && !view.lots.length && !view.waiting.lot) {
        return { what: "lot" };
    }
    return null;
}
