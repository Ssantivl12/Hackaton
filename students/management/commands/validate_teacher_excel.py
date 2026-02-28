"""
Management command: validate teacher upload template v1.

Example:
  python manage.py validate_teacher_excel --file C:\\data\\docentes_2026_I.xlsx
"""

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from students.importing.schema import TEACHER_TEMPLATE_VERSION
from students.importing.validator import validate_teacher_file


class Command(BaseCommand):
    help = "Validates teacher Excel/CSV files against IRA teacher template v1."

    def add_arguments(self, parser):
        parser.add_argument(
            "--file",
            type=str,
            required=True,
            help="Path to source file (.xlsx/.xls/.xlsm/.csv).",
        )
        parser.add_argument(
            "--sheet",
            type=str,
            default="0",
            help="Sheet name or zero-based index for Excel files. Default: 0.",
        )
        parser.add_argument(
            "--max-errors",
            type=int,
            default=30,
            help="Maximum row errors to print. Default: 30.",
        )
        parser.add_argument(
            "--normalized-out",
            type=str,
            help="Optional output path to export valid normalized rows (.csv recommended).",
        )

    def handle(self, *args, **options):
        source = Path(options["file"])
        if not source.exists():
            raise CommandError(f"File does not exist: {source}")

        sheet = self._parse_sheet_option(options["sheet"])
        max_errors = max(1, options["max_errors"])

        self.stdout.write(
            self.style.MIGRATE_HEADING(
                f"\nValidating teacher file (template {TEACHER_TEMPLATE_VERSION})...\n"
            )
        )
        self.stdout.write(f"Source: {source}")
        self.stdout.write(f"Sheet: {sheet}\n")

        try:
            result = validate_teacher_file(file_path=source, sheet_name=sheet)
        except Exception as exc:
            raise CommandError(f"Validation process failed: {exc}") from exc

        self.stdout.write(f"Rows read         : {result.total_rows}")
        self.stdout.write(f"Valid rows        : {result.valid_rows}")
        self.stdout.write(f"Row errors        : {len(result.errors)}")
        self.stdout.write(
            f"Missing columns   : {len(result.missing_required_columns)}"
        )
        self.stdout.write(f"Unknown columns   : {len(result.unknown_columns)}")

        if result.missing_required_columns:
            self.stdout.write(
                self.style.ERROR(
                    "Missing required columns: "
                    + ", ".join(result.missing_required_columns)
                )
            )

        if result.unknown_columns:
            self.stdout.write(
                self.style.WARNING(
                    "Unknown columns (ignored): " + ", ".join(result.unknown_columns)
                )
            )

        if result.file_errors:
            self.stdout.write(self.style.ERROR("\nFile-level errors:"))
            for message in result.file_errors:
                self.stdout.write(self.style.ERROR(f"- {message}"))

        if result.errors:
            self.stdout.write(self.style.WARNING("\nFirst row errors:"))
            for err in result.errors[:max_errors]:
                self.stdout.write(
                    f"- row={err.row_number} col={err.column} "
                    f"value={repr(err.value)} msg={err.message}"
                )
            remaining = len(result.errors) - max_errors
            if remaining > 0:
                self.stdout.write(
                    self.style.WARNING(f"... {remaining} additional errors not shown.")
                )

        out_path = options.get("normalized_out")
        if out_path:
            self._export_normalized(result, Path(out_path))

        if not result.is_valid:
            raise CommandError(
                "Teacher file is invalid. Fix the reported issues and upload again."
            )

        self.stdout.write(self.style.SUCCESS("\nValidation successful.\n"))

    def _parse_sheet_option(self, value: str) -> int | str:
        token = value.strip()
        if token.isdigit():
            return int(token)
        return token

    def _export_normalized(self, result, output_path: Path) -> None:
        output_path.parent.mkdir(parents=True, exist_ok=True)

        suffix = output_path.suffix.lower()
        if suffix == ".csv":
            result.normalized_df.to_csv(output_path, index=False)
        elif suffix in {".xlsx", ".xlsm", ".xls"}:
            result.normalized_df.to_excel(output_path, index=False)
        else:
            result.normalized_df.to_csv(output_path, index=False)
            output_path = output_path.with_suffix(".csv")

        self.stdout.write(
            self.style.SUCCESS(f"Normalized rows exported to: {output_path}")
        )

