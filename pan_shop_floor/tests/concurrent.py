# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import threading
import uuid

from odoo import SUPERUSER_ID, api
from odoo.modules.registry import DummyRLock, Registry
from odoo.service.model import retrying
from odoo.sql_db import db_connect
from odoo.tests import BaseCase, get_db_name


class _Transaction:
    def __init__(self, registry, dbname, uid):
        self.registry, self.dbname, self.uid = registry, dbname, uid

    def __enter__(self):
        self.cr = db_connect(self.dbname).cursor()
        self.env = api.Environment(self.cr, self.uid, {"lang": "en_US"})
        # What this transaction does comes from this registry, also in another thread.
        self.env.transaction.registry = self.registry
        return self.env

    def __exit__(self, kind, value, traceback):
        try:
            if kind is None:
                self.env.flush_all()
                self.cr.commit()
            else:
                self.cr.rollback()
        finally:
            self.env.clear()
            self.cr.close()


class ConcurrentCase(BaseCase):
    """Two people at the same moment, each in a transaction of its own that is committed: a test in one transaction
    proves nothing about that. What a test makes it removes again."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.dbname = get_db_name()
        cls.registry = Registry(cls.dbname)
        lock = Registry._lock
        Registry._lock = DummyRLock()  # held by the thread that runs the tests
        cls.addClassCleanup(setattr, Registry, "_lock", lock)

    def setUp(self):
        super().setUp()
        self.name = f"concurrent {uuid.uuid4()}"

    def transaction(self, uid=SUPERUSER_ID):
        return _Transaction(self.registry, self.dbname, uid)

    def together(self, *functions):
        """Run each in its own thread and transaction, with the retries a request gets. Every one has read the
        database before any of them writes, or the second would simply come after the first."""
        barrier = threading.Barrier(len(functions))
        results = [None] * len(functions)

        def run(index, function):
            with self.transaction() as env:
                env.cr.execute("SELECT count(*) FROM mrp_production")
                barrier.wait(20)
                try:
                    results[index] = retrying(lambda: function(env), env)
                except Exception as error:  # noqa: BLE001 - the test looks at it
                    env.cr.rollback()
                    results[index] = error

        threads = [
            threading.Thread(target=run, args=(n, function))
            for n, function in enumerate(functions)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(60)
        self.assertFalse(any(thread.is_alive() for thread in threads))
        return results
