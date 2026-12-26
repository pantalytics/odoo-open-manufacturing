import { registry } from "@web/core/registry";
import { formatFloat } from "@web/views/fields/formatters";
import { FloatField, floatField } from "@web/views/fields/float/float_field";
import { InvalidNumberError } from "@web/views/fields/parsers";

/**
 * A measurement as somebody reads it from the instrument: a dot and a comma both are the decimal sign, whatever the
 * language. A thousands sign would make 1015 of 10.15.
 */
export function parseMeasure(text) {
    const plain = String(text).replace(/\s/g, "").replace(",", ".").replace("\u2212", "-");
    if (plain === "") {
        return 0;
    }
    if (!/^[-+]?(\d+\.?\d*|\.\d+)$/.test(plain)) {
        throw new InvalidNumberError(`"${text}" is not a correct number`);
    }
    return Number(plain);
}

export class MeasureField extends FloatField {
    parse(value) {
        return parseMeasure(value);
    }

    get formattedValue() {
        return formatFloat(this.value, {
            digits: this.props.digits,
            field: this.props.record.fields[this.props.name],
            thousandsSep: "",
            trailingZeros: false,
        });
    }
}

registry.category("fields").add("pan_measure", { ...floatField, component: MeasureField });
