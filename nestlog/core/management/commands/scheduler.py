import logging
import time

from django.core.management.base import BaseCommand
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from nestlog.core.health import beat
from nestlog.core.scheduler import tick

TICK = 60


class Command(BaseCommand):
    help = "Run the background jobs (daily jobs, mail check, waiting analyses) forever."

    def handle(self, *args, **options):
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
        self._wait_for_migrations()
        self.stdout.write("Scheduler started.")
        while True:
            beat("scheduler")
            tick(timezone.now())
            time.sleep(TICK)

    def _wait_for_migrations(self):
        """The web container migrates; wait for it instead of migrating twice."""
        while True:
            executor = MigrationExecutor(connection)
            if not executor.migration_plan(executor.loader.graph.leaf_nodes()):
                return
            self.stdout.write("Waiting for database migrations…")
            time.sleep(5)
