import { patch } from "@web/core/utils/patch";
import { Step } from "@pan_shop_floor/app/order";
import { TapQueue } from "@pan_shop_floor/core/queue";

patch(Step.prototype, {
    /** Without limits the operator says whether the measure is good. */
    get isJudged() {
        const { type, judged } = this.props.step;
        return type === "pass_fail" || Boolean(judged);
    },

    give(result) {
        const { id, title, judged } = this.props.step;
        if (!judged) {
            return super.give(result);
        }
        const values = { step: id, result, measure: this.state.value };
        if (this.state.picture) {
            values.picture = this.state.picture;
        }
        if (this.state.note.trim()) {
            values.note = this.state.note.trim();
        }
        this.props.tap("step", values, title);
    },
});

patch(TapQueue.prototype, {
    /** Correct Measure: the step is still there, with what was typed. */
    answer(entry, key) {
        return key === "correct_measure" ? this.dismiss(entry) : super.answer(entry, key);
    },

    /** The picture of a tap that is asked about goes along with the yes. */
    settle(batch, answer) {
        const pictures = batch.map((entry) => entry.values.picture);
        super.settle(batch, answer);
        batch.forEach((entry, at) => {
            if (pictures[at] && entry.problem?.code === "ask") {
                entry.values.picture = pictures[at];
                this.keep(entry);
            }
        });
    },
});
