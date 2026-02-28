"""
Adaptador de dataset UCI #697 al formato del teacher template v1.

Detecta automáticamente si un DataFrame es formato UCI y lo transforma
a las columnas que espera el pipeline de importación de docentes.
Adicionalmente extrae campos ricos de UCI (financiero, matrícula, datos
personales) que no caben en el teacher template pero sí en los modelos
FinancialRecord, EnrollmentRecord y Student.

Mapeo de columnas UCI → teacher template:
  Académico:
    Curricular units 2nd sem (grade) × 5       → current_avg_grade   (escala 0-20 → 0-100)
    Curricular units 1st sem (grade) × 5        → semester_avg_grade
    Curricular units 2nd sem (enrolled)          → credits_enrolled
    Curricular units 2nd sem (approved)          → credits_passed
    enrolled - approved                          → failed_courses_current
    Course                                       → career_code
  Asistencia:
    evaluations / max(enrolled,1) × 100         → assignment_submission_rate
    (1 - without_eval / max(enrolled,1)) × 100  → attendance_rate_current
    without_eval (1st sem proxy)                 → attendance_rate_previous (derivado)
    without_eval (2nd sem)                       → absences_last_30_days
  Generados:
    "UCI-{index}"                                → student_id
    default_semester                             → enrollment_semester
    Application order                            → current_semester (proxy 1-12)
    0                                            → consecutive_absences_max
    0                                            → platform_login_frequency
    0                                            → days_since_last_attendance
    False                                        → repeated_semester
"""

from __future__ import annotations

import numpy as np
import pandas as pd

# Columnas que identifican de forma inequívoca el formato UCI
UCI_SIGNATURE_COLUMNS = {
    "Curricular units 1st sem (grade)",
    "Curricular units 2nd sem (grade)",
    "Curricular units 1st sem (enrolled)",
    "Curricular units 2nd sem (enrolled)",
    "Target",
}

# Semestre por defecto a asignar cuando el archivo no lo especifica
DEFAULT_SEMESTER = "2024-I"

# Códigos de estado civil UCI → CIVIL_STATUS_CHOICES del sistema
UCI_MARITAL_STATUS_MAP = {
    1: "single",
    2: "married",
    3: "widowed",
    4: "divorced",
    5: "union",
    6: "divorced",   # legally separated → divorced (proxy)
}

# Rangos de ocupación UCI → family_income_bracket
# Fuente: International Standard Classification of Occupations (ISCO)
UCI_OCCUPATION_TO_INCOME = {
    0: "low",          # Student
    1: "high",         # Legislators/Senior Officials
    2: "high",         # Specialists
    3: "medium_high",  # Technicians
    4: "medium_low",   # Administrative Staff
    5: "medium_low",   # Service Workers
    6: "low",          # Agricultural/Fishery Workers
    7: "medium_low",   # Craftsmen
    8: "low",          # Machine Operators / Unskilled
    9: "medium_high",  # Armed Forces
    10: "low",         # Other / Unknown
}


def is_uci_format(df: pd.DataFrame) -> bool:
    """Retorna True si el DataFrame tiene columnas características del dataset UCI."""
    cols = set(df.columns.str.strip())
    return bool(UCI_SIGNATURE_COLUMNS & cols)


def uci_to_teacher_template(
    df: pd.DataFrame,
    default_semester: str = DEFAULT_SEMESTER,
) -> pd.DataFrame:
    """
    Transforma un DataFrame en formato UCI al teacher template v1.

    Args:
        df: DataFrame con columnas UCI (separador ';' ya aplicado).
        default_semester: Semestre a asignar (formato YYYY-I o YYYY-II).

    Returns:
        DataFrame con las columnas del teacher template v1.
    """
    df = df.copy()
    df.columns = df.columns.str.strip()

    def _col(name: str, default=np.nan) -> pd.Series:
        if name in df.columns:
            return pd.to_numeric(df[name], errors="coerce")
        return pd.Series(default, index=df.index, dtype=float)

    # -----------------------------------------------------------------------
    # Columnas académicas
    # -----------------------------------------------------------------------
    enrolled_2 = _col("Curricular units 2nd sem (enrolled)").clip(lower=0)
    approved_2 = _col("Curricular units 2nd sem (approved)").clip(lower=0)
    enrolled_1 = _col("Curricular units 1st sem (enrolled)").clip(lower=0)
    evals_2    = _col("Curricular units 2nd sem (evaluations)").clip(lower=0)
    without_2  = _col("Curricular units 2nd sem (without evaluations)").clip(lower=0)
    without_1  = _col("Curricular units 1st sem (without evaluations)").clip(lower=0)
    grade_2    = _col("Curricular units 2nd sem (grade)")
    grade_1    = _col("Curricular units 1st sem (grade)")

    # Notas: UCI usa escala 0-20 → convertir a 0-100
    current_avg_grade = (grade_2 * 5).clip(0, 100)
    semester_avg_grade = (grade_1 * 5).clip(0, 100)

    # Créditos inscritos/aprobados: usar directamente los de 2do semestre
    credits_enrolled = enrolled_2.fillna(0).astype(int)
    credits_passed   = approved_2.fillna(0).clip(upper=credits_enrolled).astype(int)
    failed_courses_current = (credits_enrolled - credits_passed).clip(lower=0).astype(int)

    # Semestre académico actual: Application order como proxy (1-12 clamp)
    app_order = _col("Application order").clip(1, 12).fillna(1)
    current_semester = app_order.round().astype(int)

    # -----------------------------------------------------------------------
    # Asistencia y engagement
    # -----------------------------------------------------------------------
    safe_enrolled_2 = enrolled_2.replace(0, np.nan)
    safe_enrolled_1 = enrolled_1.replace(0, np.nan)

    # Tasa de asistencia actual: (1 - sin_eval / inscritos) * 100, clamped [0,100]
    attendance_rate_current = (
        (1 - without_2 / safe_enrolled_2) * 100
    ).clip(0, 100).fillna(100)

    # Tasa de asistencia semestre anterior (proxy)
    attendance_rate_previous = (
        (1 - without_1 / safe_enrolled_1) * 100
    ).clip(0, 100)

    # Tasa de entrega de tareas: evaluaciones / inscritos * 100, clamped [0,100]
    assignment_submission_rate = (
        (evals_2 / safe_enrolled_2) * 100
    ).clip(0, 100).fillna(0)

    # Ausencias recientes: without_evaluations del 2do semestre como proxy
    absences_last_30_days = without_2.fillna(0).astype(int)

    # -----------------------------------------------------------------------
    # Campos de carrera
    # -----------------------------------------------------------------------
    if "Course" in df.columns:
        career_code = df["Course"].astype(str).str.strip()
    else:
        career_code = pd.Series("UNKNOWN", index=df.index)

    # -----------------------------------------------------------------------
    # Identificadores generados
    # -----------------------------------------------------------------------
    student_id = pd.Series(
        [f"UCI-{i + 1:05d}" for i in range(len(df))],
        index=df.index,
    )

    # -----------------------------------------------------------------------
    # Ensamblar teacher template
    # -----------------------------------------------------------------------
    result = pd.DataFrame(
        {
            "student_id":                 student_id,
            "enrollment_semester":        default_semester,
            "career_code":                career_code,
            "current_semester":           current_semester,
            "current_avg_grade":          current_avg_grade.round(2),
            "failed_courses_current":     failed_courses_current,
            "repeated_semester":          False,
            "credits_enrolled":           credits_enrolled,
            "credits_passed":             credits_passed,
            "attendance_rate_current":    attendance_rate_current.round(2),
            "absences_last_30_days":      absences_last_30_days,
            "consecutive_absences_max":   0,
            "platform_login_frequency":   0,
            "assignment_submission_rate": assignment_submission_rate.round(2),
            "days_since_last_attendance": 0,
            # Opcionales
            "semester_avg_grade":         semester_avg_grade.round(2),
            "attendance_rate_previous":   attendance_rate_previous.round(2),
        },
        index=df.index,
    )
    return result


def uci_extract_rich_fields(
    df: pd.DataFrame,
    student_ids: list[str],
) -> list[dict]:
    """
    Extrae los campos ricos del dataset UCI que no caben en el teacher template:
    datos financieros, de matrícula y personales del estudiante.

    Args:
        df: DataFrame original en formato UCI (columnas ya stripeadas).
        student_ids: Lista de student_id generados (len == len(df)), en el
                     mismo orden que las filas de df.

    Returns:
        Lista de dicts, uno por fila, con claves:
          student_id, financial, enrollment, student_extra
    """
    df = df.copy()
    df.columns = df.columns.str.strip()

    def _num(name: str, default=np.nan) -> pd.Series:
        if name in df.columns:
            return pd.to_numeric(df[name], errors="coerce")
        return pd.Series(default, index=df.index, dtype=float)

    def _int(name: str, default: int = 0) -> pd.Series:
        return _num(name, default).fillna(default).astype(int)

    # --- Financiero ---
    tuition_up_to_date = _int("Tuition fees up to date", 1)   # 1=al día, 0=no
    has_scholarship     = _int("Scholarship holder", 0)
    is_debtor           = _int("Debtor", 0)
    mother_occ          = _int("Mother's occupation", 10)
    father_occ          = _int("Father's occupation", 10)

    # income_bracket desde ocupación del padre (mejor indicador en UCI)
    def _occ_to_income(occ: int) -> str:
        return UCI_OCCUPATION_TO_INCOME.get(int(occ), "low")

    # --- Datos personales ---
    age         = _num("Age at enrollment")
    marital_raw = _int("Marital status", 1)
    gender_raw  = _int("Gender", -1)            # 1=M, 0=F en UCI
    displaced   = _int("Displaced", 0)
    international = _int("International", 0)
    special_needs = _int("Educational special needs", 0)
    # Nota de admisión: escala 0-200 en UCI → /2 para 0-100
    admission_grade = _num("Admission grade")
    prev_qual_grade = _num("Previous qualification (grade)")

    # --- Matrícula ---
    app_order = _int("Application order", 1)

    records = []
    for i, (idx, _) in enumerate(df.iterrows()):
        sid = student_ids[i]

        # Financiero
        tup_to_date = bool(tuition_up_to_date.iloc[i])
        schol = bool(has_scholarship.iloc[i])
        debt  = bool(is_debtor.iloc[i])
        m_occ = int(mother_occ.iloc[i])
        f_occ = int(father_occ.iloc[i])
        income_bracket = _occ_to_income(f_occ) if f_occ != 10 else _occ_to_income(m_occ)

        financial = {
            "tuition_payment_status": "current" if tup_to_date else "overdue_1",
            "months_overdue":         1 if debt else 0,
            "has_scholarship":        schol,
            "scholarship_percentage": 50 if schol else 0,
            "scholarship_at_risk":    False,
            "payment_plan_active":    False,
            "family_income_bracket":  income_bracket,
            "works_while_studying":   False,
            "work_hours_per_week":    0,
            "receives_family_support": True,
        }

        # Matrícula (proxy)
        aorder = int(app_order.iloc[i])
        enrollment = {
            "days_to_enrollment":             aorder * 10,
            "enrollment_changes_count":       0,
            "career_change_history":          0,
            "previous_dropout_attempt":       False,
            "semesters_since_last_enrollment": 0,
            "enrollment_modality":            "presential",
        }

        # Datos personales del estudiante
        age_val = age.iloc[i]
        mar_val = int(marital_raw.iloc[i])
        gen_val = int(gender_raw.iloc[i])
        disp    = bool(displaced.iloc[i])
        intl    = bool(international.iloc[i])
        spec    = bool(special_needs.iloc[i])
        adm_g   = admission_grade.iloc[i]
        pq_g    = prev_qual_grade.iloc[i]

        civil_status = UCI_MARITAL_STATUS_MAP.get(mar_val, "single")
        gender = "M" if gen_val == 1 else ("F" if gen_val == 0 else None)
        has_dependents = mar_val > 1   # proxy: casado/unión = tiene responsabilidades

        # Nota de admisión: preferir Admission grade (0-200 → /2 para 0-100)
        exam_score = None
        if not np.isnan(adm_g):
            exam_score = round(float(adm_g) / 2, 2)
        elif not np.isnan(pq_g):
            exam_score = round(float(pq_g) / 2, 2)

        student_extra = {
            "age":               int(age_val) if not np.isnan(age_val) else None,
            "gender":            gender,
            "civil_status":      civil_status,
            "has_dependents":    has_dependents,
            "admission_exam_score": exam_score,
        }

        records.append({
            "student_id":    sid,
            "financial":     financial,
            "enrollment":    enrollment,
            "student_extra": student_extra,
        })

    return records
