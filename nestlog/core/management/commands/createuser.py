import os
from getpass import getpass

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = (
        "Create a nestlog account with admin rights. "
        "The password is read from NESTLOG_PASSWORD or prompted."
    )

    def add_arguments(self, parser):
        parser.add_argument("name")

    def handle(self, *args, name, **options):
        users = get_user_model().objects
        if users.filter(username=name).exists():
            raise CommandError(f"{name} already exists.")
        password = os.environ.get("NESTLOG_PASSWORD") or self.prompt_password()
        # Both members of the household are admins: the Django admin is the fallback UI.
        users.create_superuser(name, email=None, password=password)
        self.stdout.write(self.style.SUCCESS(f"Created {name}."))

    def prompt_password(self):
        password = getpass("Password: ")
        if not password or password != getpass("Password (again): "):
            raise CommandError("The passwords are empty or do not match.")
        return password
