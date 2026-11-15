import json
import sys
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser

from salute.integrations.tsa.client import MembershipAPIClient
from salute.people.models import Person
from salute.people.utils import format_phone_number

ADDRESS_PARTS = ("line1", "line2", "town", "county", "zip", "country")


DEFAULT_FIELDS = [
    *(f"registered_address>>{part}" for part in ADDRESS_PARTS),
    *(f"sending_address>>{part}" for part in ADDRESS_PARTS),
]


def nest_field(record: dict[str, Any], key: str, value: Any) -> None:
    """Store `a>>b` keys as record["a"]["b"]."""
    *parents, leaf = key.split(">>")
    for parent in parents:
        record = record.setdefault(parent, {})
    record[leaf] = value


class Command(BaseCommand):
    help = "One-off export of extra TSA person detail fields to JSONL."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("token_file", type=str, help="Path to the file containing the token")
        parser.add_argument(
            "--fields",
            nargs="+",
            default=DEFAULT_FIELDS,
            help="Raw TSA field names to export (default: addresses)",
        )
        parser.add_argument("--output", type=str, default="-", help="JSONL output path, or - for stdout")

    def handle(self, *args: str, **options: str) -> None:
        token = Path(options["token_file"]).read_text().strip()
        if not token:
            raise CommandError("No token provided.")

        request_cache_dir = Path(settings.BASE_DIR) / ".requests-cache"  # type: ignore[misc]
        request_cache_dir.mkdir(exist_ok=True)
        membership = MembershipAPIClient(auth_token=token, request_cache_dir=request_cache_dir)

        people = Person.objects.select_related("workspace_account").exclude(tsa_id=None).order_by("membership_number")

        fields: list[str] = options["fields"]  # type: ignore[assignment]
        out_path = options["output"]
        out = sys.stdout if out_path == "-" else Path(out_path).open("w")  # noqa: SIM115
        try:
            for person in people:
                raw = membership.get_person_detail_raw(person_id=person.tsa_id)
                record: dict[str, Any] = {
                    "salute_id": str(person.id),
                    "formatted_membership_number": person.formatted_membership_number,
                    "first_name": person.first_name,
                    "display_name": person.display_name,
                    "contact_email": person.contact_email,
                    "formatted_phone_number": format_phone_number(person.phone_number),
                }
                for field in fields:
                    nest_field(record, field, raw.get(field))
                out.write(json.dumps(record) + "\n")
                out.flush()
        finally:
            if out is not sys.stdout:
                out.close()
