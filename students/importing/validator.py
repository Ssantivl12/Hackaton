"""
Teacher file loader and validator for Template v1.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from .schema import (
    REQUIRED_TEACHER_COLUMNS,
    TEACHER_TEMPLATE_V1_COLUMN_MAP,
    TEACHER_TEMPLATE_V1_COLUMNS,
    ColumnSpec,
)

SEMESTER_PATTERN = re.compile(r"^\d{4}-(I|II)$")

TRUE_VALUES = {"1", "true", "t", "yes", "y", "si", "s"}
FALSE_VALUES = {"0", "false", "f", "no", "n"}

ENUM_ALIASES: dict[str, dict[str, str]] = {
    "academic_performance_trend": {
        "ascending": "ascending",
        "ascendente": "ascending",
        "stable": "stable",
        "estable": "stable",
        "descending": "descending",
        "descendente": "descending",
        "critical": "critical",
        "critico": "critical",
        "critica": "critical",
    }
}


@dataclass(frozen=True)
class RowError:
    row_number: int
    column: str
    value: Any
    message: str


@dataclass
class ValidationResult:
    is_valid: bool
    total_rows: int
    valid_rows: int
    missing_required_columns: list[str]
    unknown_columns: list[str]
    file_errors: list[str]
    errors: list[RowError]
    normalized_df: pd.DataFrame


def load_tabular_file(file_path: str | Path, sheet_name: str | int = 0) -> pd.DataFrame:
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {path}")

    suffix = path.suffix.lower()
    if suffix == ".csv":
        # Autodetectar separador: intentar con ';' (UCI), fallback a autodetección
        df = pd.read_csv(path, sep=";", dtype=object)
        if len(df.columns) == 1:
            df = pd.read_csv(path, sep=None, engine="python", dtype=object)
        return df

    if suffix in {".xlsx", ".xls", ".xlsm"}:
        return pd.read_excel(path, sheet_name=sheet_name, dtype=object)

    raise ValueError(
        f"Unsupported file extension '{suffix}'. Use .xlsx/.xls/.xlsm or .csv."
    )


def validate_teacher_file(
    file_path: str | Path,
    sheet_name: str | int = 0,
) -> ValidationResult:
    df = load_tabular_file(file_path=file_path, sheet_name=sheet_name)
    return validate_teacher_dataframe(df)


def validate_teacher_dataframe(df: pd.DataFrame) -> ValidationResult:
    working_df = df.copy()
    working_df.columns = [str(col).strip() for col in working_df.columns]
    working_df = working_df.dropna(how="all").reset_index(drop=True)

    missing_required = [
        col for col in REQUIRED_TEACHER_COLUMNS if col not in working_df.columns
    ]
    unknown_columns = [
        col for col in working_df.columns if col not in TEACHER_TEMPLATE_V1_COLUMN_MAP
    ]

    file_errors: list[str] = []
    if missing_required:
        file_errors.append(
            "Missing required columns: " + ", ".join(missing_required)
        )

    errors: list[RowError] = []
    normalized_rows: list[dict[str, Any]] = []
    seen_keys: dict[tuple[str, str], int] = {}

    for row_idx, row in working_df.iterrows():
        excel_row_number = row_idx + 2  # Header in row 1.
        normalized: dict[str, Any] = {}
        row_has_errors = False

        for spec in TEACHER_TEMPLATE_V1_COLUMNS:
            if spec.name not in working_df.columns:
                continue

            raw_value = row.get(spec.name)
            if _is_empty(raw_value):
                if spec.required:
                    row_has_errors = True
                    errors.append(
                        RowError(
                            row_number=excel_row_number,
                            column=spec.name,
                            value=raw_value,
                            message="Required field is empty.",
                        )
                    )
                normalized[spec.name] = None
                continue

            parsed, err = _parse_value(spec, raw_value)
            if err:
                row_has_errors = True
                errors.append(
                    RowError(
                        row_number=excel_row_number,
                        column=spec.name,
                        value=raw_value,
                        message=err,
                    )
                )
                normalized[spec.name] = None
                continue

            normalized[spec.name] = parsed

            if isinstance(parsed, (int, float)):
                range_err = _validate_range(spec, parsed)
                if range_err:
                    row_has_errors = True
                    errors.append(
                        RowError(
                            row_number=excel_row_number,
                            column=spec.name,
                            value=raw_value,
                            message=range_err,
                        )
                    )

        _validate_cross_field_rules(
            normalized=normalized,
            excel_row_number=excel_row_number,
            errors=errors,
        )
        if any(err.row_number == excel_row_number for err in errors):
            row_has_errors = True

        if not row_has_errors:
            key = (
                str(normalized.get("student_id", "")).strip(),
                str(normalized.get("enrollment_semester", "")).strip(),
            )
            if key in seen_keys:
                first_seen_row = seen_keys[key]
                errors.append(
                    RowError(
                        row_number=excel_row_number,
                        column="student_id,enrollment_semester",
                        value=f"{key[0]}|{key[1]}",
                        message=(
                            "Duplicate key in file. "
                            f"First seen in row {first_seen_row}."
                        ),
                    )
                )
            else:
                seen_keys[key] = excel_row_number
                normalized_rows.append(normalized)

    normalized_df = pd.DataFrame(
        normalized_rows,
        columns=[col.name for col in TEACHER_TEMPLATE_V1_COLUMNS],
    )

    result = ValidationResult(
        is_valid=(not file_errors and not errors),
        total_rows=len(working_df),
        valid_rows=len(normalized_df),
        missing_required_columns=missing_required,
        unknown_columns=unknown_columns,
        file_errors=file_errors,
        errors=errors,
        normalized_df=normalized_df,
    )
    return result


def _parse_value(spec: ColumnSpec, raw_value: Any) -> tuple[Any, str | None]:
    dtype = spec.dtype
    if dtype == "string":
        return str(raw_value).strip(), None
    if dtype == "semester":
        value = str(raw_value).strip().upper()
        if not SEMESTER_PATTERN.match(value):
            return None, "Invalid semester format. Expected YYYY-I or YYYY-II."
        return value, None
    if dtype == "integer":
        return _parse_integer(raw_value)
    if dtype == "float":
        return _parse_float(raw_value)
    if dtype == "boolean":
        return _parse_boolean(raw_value)
    if dtype == "enum":
        return _parse_enum(spec, raw_value)
    return None, f"Unsupported dtype '{dtype}' for validation."


def _parse_integer(raw_value: Any) -> tuple[int | None, str | None]:
    numeric, err = _parse_float(raw_value)
    if err:
        return None, err
    if numeric is None:
        return None, None
    if int(numeric) != numeric:
        return None, "Expected an integer value."
    return int(numeric), None


def _parse_float(raw_value: Any) -> tuple[float | None, str | None]:
    if _is_empty(raw_value):
        return None, None
    if isinstance(raw_value, (int, float)):
        return float(raw_value), None

    token = str(raw_value).strip()
    token = token.replace(",", ".")
    try:
        return float(token), None
    except ValueError:
        return None, "Expected a numeric value."


def _parse_boolean(raw_value: Any) -> tuple[bool | None, str | None]:
    token = _normalize_token(raw_value)
    if token in TRUE_VALUES:
        return True, None
    if token in FALSE_VALUES:
        return False, None
    return None, "Expected a boolean value (si/no, true/false, 1/0)."


def _parse_enum(spec: ColumnSpec, raw_value: Any) -> tuple[str | None, str | None]:
    token = _normalize_token(raw_value)
    aliases = ENUM_ALIASES.get(spec.name, {})
    canonical = aliases.get(token, token)

    allowed = set(spec.choices)
    if canonical not in allowed:
        return None, f"Invalid value. Allowed values: {', '.join(spec.choices)}."
    return canonical, None


def _validate_range(spec: ColumnSpec, value: float) -> str | None:
    if spec.min_value is not None and value < spec.min_value:
        return f"Value must be >= {spec.min_value}."
    if spec.max_value is not None and value > spec.max_value:
        return f"Value must be <= {spec.max_value}."
    return None


def _validate_cross_field_rules(
    normalized: dict[str, Any],
    excel_row_number: int,
    errors: list[RowError],
) -> None:
    credits_enrolled = normalized.get("credits_enrolled")
    credits_passed = normalized.get("credits_passed")
    if (
        isinstance(credits_enrolled, int)
        and isinstance(credits_passed, int)
        and credits_passed > credits_enrolled
    ):
        errors.append(
            RowError(
                row_number=excel_row_number,
                column="credits_passed",
                value=credits_passed,
                message="credits_passed cannot exceed credits_enrolled.",
            )
        )


def _is_empty(value: Any) -> bool:
    if value is None:
        return True
    if pd.isna(value):
        return True
    if isinstance(value, str) and not value.strip():
        return True
    return False


def _normalize_token(value: Any) -> str:
    token = str(value).strip().lower()
    token = unicodedata.normalize("NFKD", token)
    token = "".join(ch for ch in token if not unicodedata.combining(ch))
    return token

