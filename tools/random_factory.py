# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
"""What `random_run.py` runs on: people, work centers, products and orders. Quality checks and the cost of people are
there when their modules are."""

from random_model import Model, Order, Wrong


class Tablet:
    """One person at a tablet: what it showed last, and what waits to be sent."""

    def __init__(self, person, user, operator=None):
        self.person, self.user, self.operator = person, user, operator
        self.queue, self.seen, self.offline = [], {}, False


class Factory:
    def build(self):
        env, dice = self.env, self.dice
        names = env["ir.module.module"]._installed()
        self.with_checks = "pan_shop_floor_quality" in names
        self.with_cost = "pan_shop_floor_cost" in names
        self.with_books = self.with_cost and self.seed % 3 == 0
        self.house = env["stock.warehouse"].search(
            [("company_id", "=", env.company.id)], limit=1
        )
        self.stock = self.house.lot_stock_id
        self.people()
        self.centers = env["mrp.workcenter"].create(
            [{"name": "Saw", "costs_hour": 60}, {"name": "Paint", "costs_hour": 24}]
        )
        rates = dict.fromkeys(self.employees, 0)
        self.reason = env["pan.shop.floor"].reasons()[0]["id"]
        self.model = Model(self.goods(), rates, self.glue.tracking == "serial")
        if self.with_cost:
            self.centers.pan_employee_cost = True
            for person in rates:
                self.raise_cost(person)
        if self.with_books:
            self.books()
        self.orders = []
        for _n in range(dice.randint(2, 4)):
            self.make_order()

    def people(self):
        """Seeds in turn: a login each, or badges at one login."""
        env = self.env
        env.company.pan_shop_floor_sign_in = self.badges = self.seed % 2 == 1
        self.tablets, self.employees = [], {}
        login = None
        for name in ("Ann", "Bob"):
            employee = env["hr.employee"].create(
                {"name": name, "barcode": f"RANDOM{name}"}
            )
            if self.badges and login:
                user = login
            else:
                user = login = env["res.users"].create(
                    {
                        "name": name,
                        "login": f"random-{name}",
                        "group_ids": [(4, env.ref("mrp.group_mrp_user").id)],
                    }
                )
            person, key = user.id, None
            if self.badges:
                floor = env["pan.shop.floor"].with_user(user)
                person, key = employee.id, floor.sign_in(employee.barcode)["pass"]
            else:
                employee.user_id = user
            self.tablets.append(Tablet(person, user, key))
            self.employees[person] = employee

    def raise_cost(self, person):
        self.model.rates[person] = self.dice.randint(10, 90)
        self.employees[person].hourly_cost = self.model.rates[person]

    def books(self):
        """Every move of the stock and every hour of work in the journal, by way of one account for work in progress."""
        env, company = self.env, self.env.company
        chart = env["account.chart.template"]
        if not company.chart_template:
            chart._load("generic_coa", company, install_demo=False)
        self.progress = env["account.account"].create(
            {
                "name": "Work in Progress",
                "code": "RANDOM",
                "account_type": "asset_current",
            }
        )
        products = self.wood | self.glue | self.table | self.clock | self.dust
        products.property_stock_production.valuation_account_id = self.progress
        products.categ_id.property_valuation = "real_time"
        self.first_entry = env["account.move"].search([], order="id desc", limit=1).id

    def goods(self):
        """Wood; glue with lots or a number on every pot; tables, and clocks with a serial number."""
        env, dice = self.env, self.dice
        average = env["product.category"].create({"name": "Average"})
        if self.with_cost:
            average.property_cost_method = dice.choice(["average", "fifo"])
        same = {"is_storable": True, "categ_id": average.id}
        Product = env["product.product"].create
        self.wood = Product({"name": "Wood", "standard_price": 1, **same})
        tracking = dice.choice(["lot", "lot", "serial"])
        self.glue = Product({"name": "Glue", "tracking": tracking, **same})
        self.table = Product({"name": "Table", **same})
        self.clock = Product({"name": "Clock", "tracking": "serial", **same})
        self.dust = Product({"name": "Dust", **same})
        self.lots = env["stock.lot"].create(
            [
                {"name": f"G{n}", "product_id": self.glue.id}
                for n in range(3 if tracking == "lot" else 9)
            ]
        )
        stock = {"wood": 200, "table": 0, "clock": 0, "dust": 0}
        env["stock.quant"]._update_available_quantity(self.wood, self.stock, 200)
        for lot in self.lots:
            stock[lot.name] = dice.randint(3, 12) if tracking == "lot" else 1
            env["stock.quant"]._update_available_quantity(
                self.glue, self.stock, stock[lot.name], lot_id=lot
            )
        return stock

    def make_order(self):
        env, dice = self.env, self.dice
        # None: the bill of materials does not say at which operation, as Odoo makes it.
        wood_at, glue_at = dice.choice([0, 1, None]), dice.choice([0, 1, None])
        made = dice.choice(["table", "table", "clock"])
        product = {"table": self.table, "clock": self.clock}[made]
        dust_at = dice.choice([0, 1, None])
        dust = [(0, 0, {"product_id": self.dust.id, "product_qty": 1})]
        bom = env["mrp.bom"].create(
            {
                "product_tmpl_id": product.product_tmpl_id.id,
                "consumption": "warning",
                "operation_ids": [
                    (0, 0, {"name": center.name, "workcenter_id": center.id})
                    for center in self.centers
                ],
                "bom_line_ids": [
                    (0, 0, {"product_id": self.wood.id, "product_qty": 2}),
                    (0, 0, {"product_id": self.glue.id, "product_qty": 1}),
                ],
                "byproduct_ids": dust if dice.random() < 0.5 else [],
            }
        )
        for line, place in zip(bom.bom_line_ids, (wood_at, glue_at), strict=True):
            line.operation_id = bom.operation_ids[place] if place is not None else False
        if dust_at is not None:
            bom.byproduct_ids.operation_id = bom.operation_ids[dust_at]
        steps = [
            {"title": "Length", "test_type": "measure", "norm": 10},
            {"title": "Look", "test_type": "pass_fail"},
        ]
        chosen = [
            (place, step)
            for place, step in enumerate(steps)
            if self.with_checks and dice.random() < 0.5
        ]
        for place, step in chosen:
            if step["test_type"] == "measure":
                step.update(tolerance_min=9, tolerance_max=11)
            env["pan.quality.point"].create(
                {**step, "operation_id": bom.operation_ids[place].id}
            )
        few = made == "clock" or self.glue.tracking == "serial"
        record = env["mrp.production"].create(
            {
                "product_id": product.id,
                "bom_id": bom.id,
                "product_qty": dice.randint(1, 3 if few else 6),
            }
        )
        record.action_confirm()
        record.action_assign()
        order = Order(record, wood_at, glue_at, made, dust_at)
        for job, workorder in zip(order.jobs, record.workorder_ids, strict=True):
            job.titles = [step["title"] for place, step in chosen if place == job.place]
            job.checks = {title: {"state": "none", "turn": 0} for title in job.titles}
            job.asked = {p for p in self.employees if dice.random() < 0.3}
            for person in job.asked:
                workorder.pan_assigned_employee_ids += self.employees[person]
        self.orders.append(order)
        self.model.add(order)

    def make_rest(self, old):
        """The backorder Odoo made, as it should be."""
        group = self.env["mrp.production"].browse(old.id).production_group_id
        known = [order.id for order in self.orders]
        record = group.production_ids.filtered(lambda p: p.id not in known)
        if len(record) != 1 or record.product_qty != old.rest["qty"]:
            raise Wrong(
                f"{old.name}: backorder {record.mapped('product_qty')} instead of {old.rest['qty']}"
            )
        at = old.at
        order = Order(record, at["wood"], at["glue"], old.made, at["dust"])
        self.model.go_on(old, order)
        self.orders.append(order)
        self.model.add(order)
