"""
Management command to import teacher Excel/CSV files end-to-end.

Flow:
  1. Validate against Teacher Template v1.
  2. Upsert Student + AcademicRecord + AttendanceRecord.
  3. Trigger ML scoring for impacted student-semester pairs.
  4. Optionally trigger model retraining when threshold is reached.
"""

from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from students.importing.service import TeacherExcelImportService
from students.models import ImportRowError


class Command(BaseCommand):
    help = "Imports teacher Excel/CSV data and triggers scoring."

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
            default=20,
            help="Maximum row errors to print on console. Default: 20.",
        )
        parser.add_argument(
            "--no-auto-retrain",
            action="store_true",
            help="Skip automatic retraining even if the threshold is reached.",
        )

    def handle(self, *args, **options):
        source = Path(options["file"])
        if not source.exists():
            raise CommandError(f"File does not exist: {source}")

        max_errors = max(1, options["max_errors"])
        sheet = self._parse_sheet_option(options["sheet"])
        no_auto_retrain = options["no_auto_retrain"]

        self.stdout.write(self.style.MIGRATE_HEADING("\nStarting teacher import pipeline...\n"))
        self.stdout.write(f"Source: {source}")
        self.stdout.write(f"Sheet: {sheet}\n")

        service = TeacherExcelImportService()
        batch = service.run(file_path=source, sheet_name=sheet)

        self.stdout.write(f"Batch ID           : {batch.id}")
        self.stdout.write(f"Status             : {batch.status}")
        self.stdout.write(f"Rows read          : {batch.total_rows}")
        self.stdout.write(f"Rows valid         : {batch.valid_rows}")
        self.stdout.write(f"Rows processed     : {batch.processed_rows}")
        self.stdout.write(f"Rows failed        : {batch.failed_rows}")
        self.stdout.write(
            f"Missing columns    : {len(batch.missing_required_columns or [])}"
        )
        self.stdout.write(f"Unknown columns    : {len(batch.unknown_columns or [])}")

        if batch.missing_required_columns:
            self.stdout.write(
                self.style.ERROR(
                    "Missing required columns: "
                    + ", ".join(batch.missing_required_columns)
                )
            )
        if batch.unknown_columns:
            self.stdout.write(
                self.style.WARNING(
                    "Unknown columns (ignored): " + ", ".join(batch.unknown_columns)
                )
            )
        if batch.file_errors:
            self.stdout.write(self.style.ERROR("\nFile-level errors:"))
            for err in batch.file_errors:
                self.stdout.write(self.style.ERROR(f"- {err}"))

        self._print_summary(batch.summary)
        self._print_row_errors(batch.id, max_errors=max_errors)

        if batch.status != "processed":
            raise CommandError("Import finished with errors. Review batch details.")

        self.stdout.write(self.style.SUCCESS("\nImport completed successfully.\n"))

        if not no_auto_retrain:
            self._maybe_trigger_retrain()

    def _maybe_trigger_retrain(self) -> None:
        """
        Check if enough successful imports have accumulated since the last
        import-triggered retraining and, if so, launch retrain_models.

        The threshold is controlled by settings.RETRAIN_AFTER_N_IMPORTS.
        A value of 0 disables automatic retraining entirely.
        """
        from django.core.management import call_command

        from ml.models import TrainingRun
        from students.models import ImportBatch

        threshold = getattr(settings, 'RETRAIN_AFTER_N_IMPORTS', 0)
        if not threshold:
            return

        # Count successful batches since the last import-triggered TrainingRun.
        last_run = (
            TrainingRun.objects
            .filter(trigger_source='import')
            .order_by('-started_at')
            .first()
        )

        if last_run:
            count = ImportBatch.objects.filter(
                status='processed',
                finished_at__gt=last_run.started_at,
            ).count()
        else:
            count = ImportBatch.objects.filter(status='processed').count()

        remaining = threshold - count
        self.stdout.write(
            f"\n  Reentrenamiento automático: {count}/{threshold} importaciones"
            f" desde el último reentrenamiento."
        )

        if count < threshold:
            self.stdout.write(
                f"  ({remaining} importación{'es' if remaining != 1 else ''}"
                f" más para activar reentrenamiento automático)\n"
            )
            return

        self.stdout.write(
            self.style.WARNING(
                f"\n  Umbral alcanzado ({threshold} importaciones procesadas)."
                f" Iniciando reentrenamiento automático...\n"
            )
        )

        try:
            call_command(
                'retrain_models',
                triggered_by='auto:import',
                stdout=self.stdout,
                stderr=self.stderr,
            )
        except Exception as exc:
            # Retraining failure must not roll back the import.
            self.stdout.write(
                self.style.ERROR(
                    f"\n  Reentrenamiento automático falló: {exc}\n"
                    "  El import fue exitoso. Ejecuta retrain_models manualmente.\n"
                )
            )

    def _parse_sheet_option(self, value: str) -> int | str:
        token = value.strip()
        if token.isdigit():
            return int(token)
        return token

    def _print_summary(self, summary: dict | None) -> None:
        if not summary:
            return
        self.stdout.write("\nSummary:")
        for key, value in summary.items():
            self.stdout.write(f"- {key}: {value}")

    def _print_row_errors(self, batch_id: int, max_errors: int) -> None:
        errors_qs = ImportRowError.objects.filter(batch_id=batch_id).order_by("row_number", "id")
        total = errors_qs.count()
        if total == 0:
            return

        self.stdout.write(self.style.WARNING(f"\nRow errors ({total}):"))
        for err in errors_qs[:max_errors]:
            self.stdout.write(
                f"- row={err.row_number} col={err.column_name} "
                f"value={repr(err.raw_value)} msg={err.message}"
            )
        remaining = total - max_errors
        if remaining > 0:
            self.stdout.write(self.style.WARNING(f"... {remaining} additional errors not shown."))
