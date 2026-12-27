import { describe, expect, test } from "@odoo/hoot";
import { answersOf, isAnswered } from "@pan_shop_floor_quality/questions";

describe.current.tags("headless");

const questions = [
    { name: "Clean", type: "pass_fail", required: true },
    { name: "Depth", type: "measure", required: true },
    { name: "Remark", type: "text", required: false },
];

test("a measure of zero is an answer, nothing and spaces are not", () => {
    expect(isAnswered(questions, { 0: "pass" })).toBe(false);
    expect(isAnswered(questions, { 0: "pass", 1: null })).toBe(false);
    expect(isAnswered(questions, { 0: "fail", 1: 0 })).toBe(true);
    expect(isAnswered([questions[2]], { 0: "  " })).toBe(true);
    expect(isAnswered([{ ...questions[2], required: true }], { 0: "  " })).toBe(false);
});

test("each question goes with its name, in order", () => {
    expect(answersOf(questions, { 1: 2.5, 0: "pass", 2: " " })).toEqual([
        { name: "Clean", value: "pass" },
        { name: "Depth", value: 2.5 },
        { name: "Remark", value: null },
    ]);
});
