"""
Data contract for Teacher Template v1 uploads.

This schema is intentionally strict for required columns and permissive for
optional columns, so we can reject incomplete files early while still allowing
incremental data quality improvements over time.
"""

from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True)
class ColumnSpec:
    name: str
    dtype: str
    required: bool
    description: str
    min_value: float | None = None
    max_value: float | None = None
    choices: tuple[str, ...] = ()


TEACHER_TEMPLATE_VERSION = "v1"


TEACHER_TEMPLATE_V1_COLUMNS: tuple[ColumnSpec, ...] = (
    ColumnSpec(
        name="student_id",
        dtype="string",
        required=True,
        description="Unique student identifier.",
    ),
    ColumnSpec(
        name="enrollment_semester",
        dtype="semester",
        required=True,
        description="Current enrollment semester (format: YYYY-I or YYYY-II).",
    ),
    ColumnSpec(
        name="career_code",
        dtype="string",
        required=True,
        description="Student career code.",
    ),
    ColumnSpec(
        name="current_semester",
        dtype="integer",
        required=True,
        description="Current academic semester number.",
        min_value=1,
        max_value=20,
    ),
    ColumnSpec(
        name="current_avg_grade",
        dtype="float",
        required=True,
        description="Current cumulative average grade.",
        min_value=0.0,
        max_value=100.0,
    ),
    ColumnSpec(
        name="failed_courses_current",
        dtype="integer",
        required=True,
        description="Failed courses in current semester.",
        min_value=0,
    ),
    ColumnSpec(
        name="repeated_semester",
        dtype="boolean",
        required=True,
        description="Whether the student has repeated a full semester.",
    ),
    ColumnSpec(
        name="credits_enrolled",
        dtype="integer",
        required=True,
        description="Credits enrolled in current semester.",
        min_value=0,
    ),
    ColumnSpec(
        name="credits_passed",
        dtype="integer",
        required=True,
        description="Credits passed in current semester.",
        min_value=0,
    ),
    ColumnSpec(
        name="attendance_rate_current",
        dtype="float",
        required=True,
        description="Attendance rate in current semester.",
        min_value=0.0,
        max_value=100.0,
    ),
    ColumnSpec(
        name="absences_last_30_days",
        dtype="integer",
        required=True,
        description="Absences in the last 30 days.",
        min_value=0,
    ),
    ColumnSpec(
        name="consecutive_absences_max",
        dtype="integer",
        required=True,
        description="Maximum consecutive absences.",
        min_value=0,
    ),
    ColumnSpec(
        name="platform_login_frequency",
        dtype="integer",
        required=True,
        description="LMS/platform login count in the last 30 days.",
        min_value=0,
    ),
    ColumnSpec(
        name="assignment_submission_rate",
        dtype="float",
        required=True,
        description="Assignment submission rate.",
        min_value=0.0,
        max_value=100.0,
    ),
    ColumnSpec(
        name="days_since_last_attendance",
        dtype="integer",
        required=True,
        description="Days since the last attendance event.",
        min_value=0,
    ),
    ColumnSpec(
        name="semester_avg_grade",
        dtype="float",
        required=False,
        description="Current semester average grade.",
        min_value=0.0,
        max_value=100.0,
    ),
    ColumnSpec(
        name="failed_courses_accumulated",
        dtype="integer",
        required=False,
        description="Accumulated failed courses.",
        min_value=0,
    ),
    ColumnSpec(
        name="expected_credits",
        dtype="integer",
        required=False,
        description="Expected credits for current student progression.",
        min_value=0,
    ),
    ColumnSpec(
        name="attendance_rate_previous",
        dtype="float",
        required=False,
        description="Attendance rate in previous semester.",
        min_value=0.0,
        max_value=100.0,
    ),
    ColumnSpec(
        name="late_arrivals_count",
        dtype="integer",
        required=False,
        description="Late arrivals count.",
        min_value=0,
    ),
    ColumnSpec(
        name="academic_performance_trend",
        dtype="enum",
        required=False,
        description="Academic performance trend.",
        choices=("ascending", "stable", "descending", "critical"),
    ),
)


TEACHER_TEMPLATE_V1_COLUMN_MAP = {
    col.name: col for col in TEACHER_TEMPLATE_V1_COLUMNS
}

REQUIRED_TEACHER_COLUMNS = tuple(
    col.name for col in TEACHER_TEMPLATE_V1_COLUMNS if col.required
)

OPTIONAL_TEACHER_COLUMNS = tuple(
    col.name for col in TEACHER_TEMPLATE_V1_COLUMNS if not col.required
)


def get_teacher_schema_columns() -> tuple[ColumnSpec, ...]:
    return TEACHER_TEMPLATE_V1_COLUMNS


def get_required_teacher_columns() -> tuple[str, ...]:
    return REQUIRED_TEACHER_COLUMNS


def get_optional_teacher_columns() -> tuple[str, ...]:
    return OPTIONAL_TEACHER_COLUMNS


def is_known_teacher_column(column_name: str) -> bool:
    return column_name in TEACHER_TEMPLATE_V1_COLUMN_MAP


def iter_known_teacher_columns(column_names: Iterable[str]) -> list[str]:
    return [name for name in column_names if is_known_teacher_column(name)]

