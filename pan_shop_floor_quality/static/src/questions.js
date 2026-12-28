import { Component, useState } from "@odoo/owl";
import { patch } from "@web/core/utils/patch";
import { Step } from "@pan_shop_floor/app/order";
import { amount, Numpad } from "@pan_shop_floor/app/panels";

const isGiven = (value) => value !== null && value !== undefined && value !== "";

/** What a worksheet sends: a name and a value for each question, in their order. */
export function answersOf(questions, values) {
    return questions.map(({ name }, at) => {
        const value = typeof values[at] === "string" ? values[at].trim() : values[at];
        return { name, value: isGiven(value) ? value : null };
    });
}

/** Whether every question that has to be answered is. */
export function isAnswered(questions, values) {
    return answersOf(questions, values).every(({ value }, at) => value !== null || !questions[at].required);
}

/** The questions of a worksheet, one under the other. */
export class Questions extends Component {
    static template = "pan_shop_floor_quality.Questions";
    static components = { Numpad };
    static props = { questions: Array, values: Object };

    setup() {
        this.state = useState({ open: null });
        this.amount = amount;
    }

    choose(at, value) {
        this.props.values[at] = value;
        this.state.open = null;
    }

    toggle(at) {
        this.state.open = this.state.open === at ? null : at;
    }
}

patch(Step.prototype, {
    setup() {
        super.setup();
        this.values = useState({});
    },

    get canConfirm() {
        const { type, questions } = this.props.step;
        return type === "worksheet" ? isAnswered(questions, this.values) : super.canConfirm;
    },

    give(result) {
        const { id, type, title, questions } = this.props.step;
        if (type !== "worksheet") {
            return super.give(result);
        }
        const values = { step: id, answers: answersOf(questions, this.values) };
        if (this.state.picture) {
            values.picture = this.state.picture;
        }
        if (this.state.note.trim()) {
            values.note = this.state.note.trim();
        }
        this.props.tap("step", values, title);
    },
});

Step.components = { ...Step.components, Questions };
