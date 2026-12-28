// Copyright 2026 Pantalytics B.V.
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
// A small factory of its own per run: people, work centers, a table with steps, a paint with lots.
const {RUN, Session} = require("./lib.cjs");

class Factory {
    async setup() {
        const s = (this.admin = await new Session().login("admin"));
        this.company = (await s.call("res.users", "read", [[2], ["company_id"]]))[0].company_id[0];
        const houses = await s.call("stock.warehouse", "search_read", [
            [["company_id", "=", this.company]],
            ["lot_stock_id", "in_type_id", "manu_type_id"],
        ]);
        [this.stock, this.receipts, this.make] = [houses[0].lot_stock_id[0], houses[0].in_type_id[0], houses[0].manu_type_id[0]];
        this.supplier = await s.ref("stock.stock_location_suppliers");
        this.operator = await this.person("operator", "mrp.group_mrp_user");
        this.operator2 = await this.person("operator2", "mrp.group_mrp_user");
        this.worker = await this.person("worker", "stock.group_stock_user");
        this.saw = await s.create("mrp.workcenter", {name: `Saw ${RUN}`});
        this.paint = await s.create("mrp.workcenter", {name: `Assembly ${RUN}`});
        this.wood = await this.product("Oak plank", {barcode: `WOOD${RUN}`});
        this.glue = await this.product("Glue", {tracking: "lot"});
        this.lot = `G1-${RUN}`;
        const lot = await s.create("stock.lot", {name: this.lot, product_id: this.glue});
        await this.quant(this.wood, 1000);
        await this.quant(this.glue, 50, lot);
        this.table = await this.product("Table");
        this.tableBom = await this.bom(this.table, [[this.wood, 4]], ["Sawing", "Assembly"]);
        this.sawing = this.tableBom.operations[0];
        this.point("Safety", {operation_id: this.sawing, test_type: "instructions", sequence: 1, note: "<p>Goggles and gloves on.</p><p>Guard down before the saw starts.</p>"});
        await this.point("Length", {operation_id: this.sawing, test_type: "measure", sequence: 2, norm: 120, tolerance_min: 119.5, tolerance_max: 120.5, norm_unit: "cm", failure_message: "<p>Put it aside and call the foreman.</p>"});
        await this.point("Edges", {operation_id: this.sawing, test_type: "pass_fail", sequence: 3});
        await this.point("Photo", {operation_id: this.sawing, test_type: "picture", sequence: 4});
        this.chair = await this.product("Chair", {tracking: "lot"});
        await this.bom(this.chair, [[this.glue, 1]], ["Gluing"]);
        this.shelf = await this.product("Shelf");
        await this.bom(this.shelf, [[this.wood, 2]], ["Cutting"]);
        return this;
    }
    async person(name, group) {
        const s = this.admin;
        const login = `${name}-${RUN}`;
        const id = await s.create("res.users", {
            name: name[0].toUpperCase() + name.slice(1),
            login,
            password: login,
            group_ids: [[4, await s.ref(group)]],
        });
        return {id, login};
    }
    product(name, vals = {}) {
        return this.admin.create("product.product", {name: `${name} ${RUN}`, is_storable: true, ...vals});
    }
    async quant(product, quantity, lot = false) {
        const id = await this.admin.create("stock.quant", {product_id: product, location_id: this.stock, inventory_quantity: quantity, lot_id: lot});
        await this.admin.call("stock.quant", "action_apply_inventory", [[id]]).catch(() => {});
    }
    async bom(product, components, operations) {
        const s = this.admin;
        const template = (await s.call("product.product", "read", [[product], ["product_tmpl_id"]]))[0].product_tmpl_id[0];
        const id = await s.create("mrp.bom", {
            product_tmpl_id: template,
            operation_ids: operations.map((name, n) => [0, 0, {name, sequence: n, workcenter_id: n ? this.paint : this.saw, time_cycle_manual: 10}]),
        });
        const ids = await s.call("mrp.routing.workcenter", "search", [[["bom_id", "=", id]]]);
        for (const [component, quantity] of components) {
            await s.create("mrp.bom.line", {bom_id: id, product_id: component, product_qty: quantity, operation_id: ids[0]});
        }
        return {id, operations: ids};
    }
    template(name, question_ids) {
        return this.admin.create("pan.quality.template", {name, company_id: this.company, question_ids});
    }
    point(title, vals) {
        return this.admin.create("pan.quality.point", {title, company_id: this.company, ...vals});
    }
    async order(product, quantity) {
        const s = this.admin;
        const id = await s.create("mrp.production", {product_id: product, product_qty: quantity});
        await s.call("mrp.production", "action_confirm", [[id]]);
        await s.call("mrp.production", "action_assign", [[id]]);
        const workorders = await s.call("mrp.workorder", "search", [[["production_id", "=", id]]]);
        return {id, workorders, name: await s.get("mrp.production", id, "name")};
    }
    async receipt(product, quantity) {
        const s = this.admin;
        const places = {location_id: this.supplier, location_dest_id: this.stock};
        const id = await s.create("stock.picking", {
            picking_type_id: this.receipts,
            ...places,
            move_ids: [[0, 0, {product_id: product, product_uom_qty: quantity, ...places}]],
        });
        await s.call("stock.picking", "action_confirm", [[id]]);
        return id;
    }
    state(model, id) {
        return this.admin.get(model, id, "state");
    }
}
module.exports = {Factory};
