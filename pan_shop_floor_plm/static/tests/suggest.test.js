import { describe, expect, test } from "@odoo/hoot";
import { suggestion } from "@pan_shop_floor_plm/suggest";

describe.current.tags("headless");

const filled = (values) => ({ what: "text", title: "", note: "", picture: "", ...values });

test("says enough", () => {
    expect(suggestion(filled({ note: " Turn it " }), null)).toEqual({ what: "text", note: "Turn it", picture: "" });
    expect(suggestion(filled({ note: "  " }), null)).toBe(null);
    expect(suggestion(filled({ picture: "abc" }), null)).toBe(null);
    expect(suggestion(filled({ what: "new", note: "Turn it" }), null)).toBe(null);
    expect(suggestion(filled({ what: "new", title: " Turn " }), null)).toEqual({
        what: "new",
        title: "Turn",
        note: "",
        picture: "",
    });
});

test("a step: words or a picture, and which one", () => {
    const step = { id: 5, title: "Look" };
    expect(suggestion(filled({ what: "step" }), step)).toBe(null);
    expect(suggestion(filled({ what: "step", note: "Twice" }), null)).toBe(null);
    expect(suggestion(filled({ what: "step", picture: "abc" }), step)).toEqual({
        what: "step",
        note: "",
        picture: "abc",
        step: 5,
    });
});
