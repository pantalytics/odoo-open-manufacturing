import { describe, expect, test } from "@odoo/hoot";
import { failedValues } from "@pan_shop_floor_quality/failed";

describe.current.tags("headless");

test("a part has its amount, all of it does not", () => {
    const from = { total: 10, lots: [] };
    expect(failedValues(from, { value: 2, chosen: [] })).toEqual({ quantity: 2 });
    expect(failedValues(from, { value: 10, chosen: [] })).toEqual({});
});

test("serial numbers by name", () => {
    const from = { total: 3, lots: ["A", "B", "C"] };
    expect(failedValues(from, { value: 3, chosen: ["B"] })).toEqual({ lots: { B: 1 } });
    expect(failedValues(from, { value: 3, chosen: ["C", "B", "A"] })).toEqual({});
});
