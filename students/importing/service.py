"""
Teacher import pipeline service:
validate file -> persist academic/attendance data -> run scoring.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
from django.db import transaction
from django.utils import timezone

from academic.models import AcademicRecord
from attendance.models import AttendanceRecord
from ml.scoring.pipeline import score_student
from students.models import ImportBatch, ImportRowError, ImportRowResult, Student

from .schema import TEACHER_TEMPLATE_VERSION
from .uci_adapter import is_uci_format, uci_extract_rich_fields, uci_to_teacher_template
from .validator import ValidationResult, load_tabular_file, validate_teacher_dataframe, validate_teacher_file


class TeacherExcelImportService:
    """End-to-end import pipeline for teacher template files."""

    def run(self, file_path: str | Path, sheet_name: str | int = 0) -> ImportBatch:
        source_path = Path(file_path)

        batch = ImportBatch.objects.create(
            template_version=TEACHER_TEMPLATE_VERSION,
            source_filename=source_path.name,
            source_path=str(source_path),
            status='uploaded',
            started_at=timezone.now(),
        )

        try:
            raw_df = load_tabular_file(file_path=source_path, sheet_name=sheet_name)
            uci_rich_records: list[dict] | None = None
            if is_uci_format(raw_df):
                uci_raw = raw_df.copy()
                uci_raw.columns = uci_raw.columns.str.strip()
                # Generar IDs en el mismo orden que uci_to_teacher_template
                uci_student_ids = [f"UCI-{i + 1:05d}" for i in range(len(uci_raw))]
                uci_rich_records = uci_extract_rich_fields(uci_raw, uci_student_ids)
                raw_df = uci_to_teacher_template(raw_df)
            validation = validate_teacher_dataframe(raw_df)
        except Exception as exc:
            batch.status = 'failed'
            batch.file_errors = [f"Validation could not run: {exc}"]
            batch.finished_at = timezone.now()
            batch.save(
                update_fields=[
                    'status',
                    'file_errors',
                    'finished_at',
                    'updated_at',
                ]
            )
            return batch

        self._persist_validation(batch, validation)
        if not validation.is_valid:
            batch.status = 'failed'
            batch.finished_at = timezone.now()
            batch.summary = {
                'reason': 'validation_failed',
                'row_errors': len(validation.errors),
            }
            batch.save(update_fields=['status', 'finished_at', 'summary', 'updated_at'])
            return batch

        batch.status = 'validated'
        batch.save(update_fields=['status', 'updated_at'])

        processed_rows, failed_rows, processed_keys, student_cache = self._persist_rows(
            batch=batch,
            normalized_df=validation.normalized_df,
        )

        # Persistir datos ricos de UCI (financiero, matrícula, personales)
        if uci_rich_records:
            self._persist_uci_rich_records(
                rich_records=uci_rich_records,
                student_cache=student_cache,
                enrollment_semester=validation.normalized_df['enrollment_semester'].iloc[0]
                if len(validation.normalized_df) > 0 else None,
            )

        scoring_summary = self._run_scoring(
            batch=batch,
            processed_keys=processed_keys,
            student_cache=student_cache,
        )

        batch.processed_rows = processed_rows
        batch.failed_rows = failed_rows
        batch.summary = {
            'processed_student_semesters': len(processed_keys),
            'scoring': scoring_summary,
        }

        if failed_rows == 0 and scoring_summary['scoring_errors'] == 0:
            batch.status = 'processed'
        else:
            batch.status = 'failed'

        batch.finished_at = timezone.now()
        batch.save(
            update_fields=[
                'processed_rows',
                'failed_rows',
                'summary',
                'status',
                'finished_at',
                'updated_at',
            ]
        )
        return batch

    def _persist_validation(self, batch: ImportBatch, validation: ValidationResult) -> None:
        batch.total_rows = validation.total_rows
        batch.valid_rows = validation.valid_rows
        batch.missing_required_columns = validation.missing_required_columns
        batch.unknown_columns = validation.unknown_columns
        batch.file_errors = validation.file_errors
        batch.save(
            update_fields=[
                'total_rows',
                'valid_rows',
                'missing_required_columns',
                'unknown_columns',
                'file_errors',
                'updated_at',
            ]
        )

        if validation.errors:
            ImportRowError.objects.bulk_create(
                [
                    ImportRowError(
                        batch=batch,
                        row_number=err.row_number,
                        column_name=err.column,
                        raw_value=self._safe_to_string(err.value),
                        message=err.message,
                    )
                    for err in validation.errors
                ]
            )

    def _persist_rows(
        self,
        batch: ImportBatch,
        normalized_df: pd.DataFrame,
    ) -> tuple[int, int, set[tuple[str, str]], dict[str, Any]]:
        processed_rows = 0
        failed_rows = 0
        processed_keys: set[tuple[str, str]] = set()
        student_cache: dict[str, Any] = {}  # student_id → Student instance

        for idx, row in normalized_df.iterrows():
            row_number = idx + 2
            row_data = row.to_dict()
            student_id = str(row_data.get('student_id', '')).strip()
            semester = str(row_data.get('enrollment_semester', '')).strip()

            try:
                with transaction.atomic():
                    student, student_created = self._upsert_student(row_data)
                    academic_created = self._upsert_academic_record(student, row_data)
                    attendance_created = self._upsert_attendance_record(student, row_data)
                    financial_created = self._upsert_financial_record(student, row_data)
                    enrollment_created = self._upsert_enrollment_record(student, row_data)

                    processed_rows += 1
                    processed_keys.add((student.student_id, semester))
                    student_cache[student.student_id] = student

                    parts = [
                        f"student={'created' if student_created else 'updated'}",
                        f"academic={'created' if academic_created else 'updated'}",
                        f"attendance={'created' if attendance_created else 'updated'}",
                    ]
                    if financial_created is not False:
                        parts.append(f"financial={'created' if financial_created else 'updated'}")
                    if enrollment_created is not False:
                        parts.append(f"enrollment={'created' if enrollment_created else 'updated'}")
                    action = ", ".join(parts)
                    ImportRowResult.objects.create(
                        batch=batch,
                        row_number=row_number,
                        student=student,
                        student_id_value=student.student_id,
                        enrollment_semester=semester,
                        status='processed',
                        message=action,
                    )
            except Exception as exc:
                failed_rows += 1
                ImportRowResult.objects.create(
                    batch=batch,
                    row_number=row_number,
                    student=None,
                    student_id_value=student_id,
                    enrollment_semester=semester,
                    status='failed',
                    message=str(exc),
                )
                ImportRowError.objects.create(
                    batch=batch,
                    row_number=row_number,
                    column_name='processing',
                    raw_value=f"{student_id}|{semester}",
                    message=str(exc),
                )

        return processed_rows, failed_rows, processed_keys, student_cache

    def _run_scoring(
        self,
        batch: ImportBatch,
        processed_keys: set[tuple[str, str]],
        student_cache: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        risk_summary = {'low': 0, 'medium': 0, 'high': 0, 'critical': 0}
        alerts_generated_or_updated = 0
        no_data = 0
        no_models = 0
        scoring_errors = 0
        cache = student_cache or {}

        for student_id, semester in sorted(processed_keys):
            try:
                student = cache.get(student_id) or Student.objects.get(student_id=student_id)
                result = score_student(student, semester, verbose=False)
                status = result.get('status')

                if status == 'ok':
                    level = result.get('risk_level', 'low')
                    if level not in risk_summary:
                        risk_summary[level] = 0
                    risk_summary[level] += 1
                    if result.get('alert') is not None:
                        alerts_generated_or_updated += 1
                elif status == 'no_data':
                    no_data += 1
                elif status == 'no_models':
                    no_models += 1
                else:
                    scoring_errors += 1
                    ImportRowError.objects.create(
                        batch=batch,
                        row_number=0,
                        column_name='scoring',
                        raw_value=f"{student_id}|{semester}",
                        message=f"Unexpected scoring status: {status}",
                    )
            except Exception as exc:
                scoring_errors += 1
                ImportRowError.objects.create(
                    batch=batch,
                    row_number=0,
                    column_name='scoring',
                    raw_value=f"{student_id}|{semester}",
                    message=str(exc),
                )

        return {
            'risk_summary': risk_summary,
            'alerts_generated_or_updated': alerts_generated_or_updated,
            'no_data': no_data,
            'no_models': no_models,
            'scoring_errors': scoring_errors,
        }

    def _persist_uci_rich_records(
        self,
        rich_records: list[dict],
        student_cache: dict[str, Any],
        enrollment_semester: str | None,
    ) -> None:
        """
        Persiste FinancialRecord, EnrollmentRecord y campos extra de Student
        extraídos del dataset UCI. Solo actúa sobre estudiantes que se
        importaron exitosamente (presentes en student_cache).
        """
        from datetime import date

        from enrollment.models import EnrollmentRecord
        from financial.models import FinancialRecord

        semester = enrollment_semester or "2024-I"

        for rec in rich_records:
            sid = rec["student_id"]
            student = student_cache.get(sid)
            if student is None:
                continue

            # --- Actualizar campos extra del estudiante ---
            extra = rec.get("student_extra", {})
            changed = False
            for field, value in extra.items():
                if value is not None and getattr(student, field, None) != value:
                    setattr(student, field, value)
                    changed = True
            if changed:
                try:
                    student.save(update_fields=list(extra.keys()))
                except Exception:
                    pass

            # --- FinancialRecord ---
            fin_data = rec.get("financial", {})
            try:
                FinancialRecord.objects.update_or_create(
                    student=student,
                    enrollment_semester=semester,
                    defaults=fin_data,
                )
            except Exception:
                pass

            # --- EnrollmentRecord ---
            enr_data = rec.get("enrollment", {})
            enr_data["enrollment_date"] = date.today()
            try:
                EnrollmentRecord.objects.update_or_create(
                    student=student,
                    enrollment_semester=semester,
                    defaults=enr_data,
                )
            except Exception:
                pass

    def _upsert_student(self, row_data: dict[str, Any]) -> tuple[Student, bool]:
        student_id = str(row_data['student_id']).strip()
        semester = str(row_data['enrollment_semester']).strip()
        entry_year = self._extract_entry_year(semester)
        defaults = {
            'career_code': str(row_data['career_code']).strip(),
            'entry_year': entry_year,
        }
        student, created = Student.objects.update_or_create(student_id=student_id, defaults=defaults)

        # Actualizar campos personales opcionales si vienen en el template
        personal_update: dict[str, Any] = {}
        age = self._optional_int(row_data.get('age'))
        if age is not None:
            personal_update['age'] = age
        civil_status = self._optional_string(row_data.get('civil_status'))
        if civil_status is not None:
            personal_update['civil_status'] = civil_status
        has_dependents = self._none_if_missing(row_data.get('has_dependents'))
        if has_dependents is not None:
            personal_update['has_dependents'] = bool(has_dependents)
        admission_score = self._optional_float(row_data.get('admission_exam_score'))
        if admission_score is not None:
            personal_update['admission_exam_score'] = admission_score

        if personal_update:
            for field, value in personal_update.items():
                setattr(student, field, value)
            student.save(update_fields=list(personal_update.keys()))

        return student, created

    def _upsert_academic_record(self, student: Student, row_data: dict[str, Any]) -> bool:
        semester = str(row_data['enrollment_semester']).strip()

        current_avg_grade = float(row_data['current_avg_grade'])
        semester_avg_grade = self._optional_float(row_data.get('semester_avg_grade'))
        expected_credits = self._optional_int(row_data.get('expected_credits'))

        defaults = {
            'current_semester': int(row_data['current_semester']),
            'current_avg_grade': current_avg_grade,
            'semester_avg_grade': (
                semester_avg_grade
                if semester_avg_grade is not None
                else current_avg_grade
            ),
            'failed_courses_current': int(row_data['failed_courses_current']),
            'failed_courses_accumulated': self._optional_int(
                row_data.get('failed_courses_accumulated'),
                default=0,
            ),
            'repeated_semester': bool(row_data['repeated_semester']),
            'credits_enrolled': int(row_data['credits_enrolled']),
            'credits_passed': int(row_data['credits_passed']),
            'expected_credits': (
                expected_credits
                if expected_credits is not None
                else int(row_data['credits_enrolled'])
            ),
            'academic_performance_trend': self._optional_string(
                row_data.get('academic_performance_trend')
            ),
        }
        _, created = AcademicRecord.objects.update_or_create(
            student=student,
            enrollment_semester=semester,
            defaults=defaults,
        )
        return created

    def _upsert_attendance_record(self, student: Student, row_data: dict[str, Any]) -> bool:
        semester = str(row_data['enrollment_semester']).strip()

        defaults = {
            'attendance_rate_current': float(row_data['attendance_rate_current']),
            'attendance_rate_previous': self._optional_float(
                row_data.get('attendance_rate_previous')
            ),
            'absences_last_30_days': int(row_data['absences_last_30_days']),
            'consecutive_absences_max': int(row_data['consecutive_absences_max']),
            'late_arrivals_count': self._optional_int(
                row_data.get('late_arrivals_count'),
                default=0,
            ),
            'platform_login_frequency': int(row_data['platform_login_frequency']),
            'assignment_submission_rate': self._optional_float(
                row_data.get('assignment_submission_rate')
            ),
            'days_since_last_attendance': int(row_data['days_since_last_attendance']),
        }
        _, created = AttendanceRecord.objects.update_or_create(
            student=student,
            enrollment_semester=semester,
            defaults=defaults,
        )
        return created

    def _upsert_financial_record(self, student: Student, row_data: dict[str, Any]) -> bool:
        """
        Crea o actualiza FinancialRecord desde las columnas financieras opcionales del template.
        Solo actúa si al menos un campo financiero está presente. Retorna True si creó/actualizó.
        """
        from financial.models import FinancialRecord

        FINANCIAL_FIELDS_DEFAULTS = [
            ('tuition_payment_status', None),
            ('months_overdue', None),
            ('has_scholarship', None),
            ('scholarship_percentage', None),
            ('scholarship_at_risk', None),
            ('family_income_bracket', None),
            ('works_while_studying', None),
            ('work_hours_per_week', None),
        ]

        defaults: dict[str, Any] = {}
        for field, _ in FINANCIAL_FIELDS_DEFAULTS:
            raw = self._none_if_missing(row_data.get(field))
            if raw is None:
                continue
            if field in ('tuition_payment_status', 'family_income_bracket'):
                defaults[field] = str(raw)
            elif field in ('has_scholarship', 'scholarship_at_risk', 'works_while_studying'):
                defaults[field] = bool(raw)
            elif field == 'scholarship_percentage':
                defaults[field] = float(raw)
            elif field in ('months_overdue', 'work_hours_per_week'):
                defaults[field] = int(raw)

        if not defaults:
            return False

        semester = str(row_data['enrollment_semester']).strip()
        _, created = FinancialRecord.objects.update_or_create(
            student=student,
            enrollment_semester=semester,
            defaults=defaults,
        )
        return created

    def _upsert_enrollment_record(self, student: Student, row_data: dict[str, Any]) -> bool:
        """
        Crea o actualiza EnrollmentRecord desde las columnas de matrícula opcionales del template.
        Solo actúa si al menos un campo de matrícula está presente. Retorna True si creó/actualizó.
        """
        from datetime import date

        from enrollment.models import EnrollmentRecord

        ENROLLMENT_FIELDS = [
            ('days_to_enrollment', None),
            ('enrollment_changes_count', None),
            ('career_change_history', None),
            ('previous_dropout_attempt', None),
            ('enrollment_modality', None),
        ]

        defaults: dict[str, Any] = {}
        for field, _ in ENROLLMENT_FIELDS:
            raw = self._none_if_missing(row_data.get(field))
            if raw is None:
                continue
            if field == 'enrollment_modality':
                defaults[field] = str(raw)
            elif field == 'previous_dropout_attempt':
                defaults[field] = bool(raw)
            else:
                defaults[field] = int(raw)

        if not defaults:
            return False

        defaults['enrollment_date'] = date.today()
        semester = str(row_data['enrollment_semester']).strip()
        _, created = EnrollmentRecord.objects.update_or_create(
            student=student,
            enrollment_semester=semester,
            defaults=defaults,
        )
        return created

    def _extract_entry_year(self, semester: str) -> int:
        try:
            return int(str(semester).split('-', maxsplit=1)[0])
        except Exception:
            return timezone.now().year

    def _optional_int(self, value: Any, default: int | None = None) -> int | None:
        parsed = self._none_if_missing(value)
        if parsed is None:
            return default
        return int(parsed)

    def _optional_float(self, value: Any) -> float | None:
        parsed = self._none_if_missing(value)
        if parsed is None:
            return None
        return float(parsed)

    def _optional_string(self, value: Any) -> str | None:
        parsed = self._none_if_missing(value)
        if parsed is None:
            return None
        token = str(parsed).strip()
        return token or None

    def _none_if_missing(self, value: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, str) and not value.strip():
            return None
        if pd.isna(value):
            return None
        return value

    def _safe_to_string(self, value: Any) -> str:
        if value is None:
            return ''
        try:
            if pd.isna(value):
                return ''
        except Exception:
            pass
        return str(value)

