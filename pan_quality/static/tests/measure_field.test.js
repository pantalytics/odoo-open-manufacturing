import { describe, expect, test } from "@odoo/hoot";
import { parseMeasure } from "@pan_quality/measure_field";

describe.current.tags("headless");

test("a dot and a comma are both the decimal sign", () => {
    expect(parseMeasure("10.15")).toBe(10.15);
    expect(parseMeasure("10,15")).toBe(10.15);
    expect(parseMeasure("-0,5")).toBe(-0.5);
    expect(parseMeasure(" 1 015 ")).toBe(1015);
    expect(parseMeasure("")).toBe(0);
});

test("two signs are not guessed at", () => {
    for (const text of ["1.234,5", "1,234.5", "1.2.3", "ten", "1e5", "-"]) {
        expect(() => parseMeasure(text)).toThrow();
    }
});
