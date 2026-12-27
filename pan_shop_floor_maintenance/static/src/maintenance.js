import { Component, onMounted, useRef, useState } from "@odoo/owl";
import { Order } from "@pan_shop_floor/app/order";
import { Panel, PictureButton } from "@pan_shop_floor/app/panels";

export class MaintenancePanel extends Component {
    static template = "pan_shop_floor_maintenance.MaintenancePanel";
    static components = { Panel, PictureButton };
    static props = { equipment: Array, onDone: Function, close: Function };

    setup() {
        this.state = useState({ title: "", equipment: null, picture: "" });
        this.input = useRef("title");
        onMounted(() => this.input.el.focus());
    }

    /** One tap chooses, the next one does not. */
    choose({ id }) {
        this.state.equipment = this.state.equipment === id ? null : id;
    }

    confirm() {
        const { title, equipment, picture } = this.state;
        this.props.onDone({ title: title.trim(), equipment, picture });
    }
}

Order.components = { ...Order.components, MaintenancePanel };
