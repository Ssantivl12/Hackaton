"""
Extrae los vectores de features para cada capa desde los modelos Django.

Mapea los campos de los modelos (AcademicRecord, AttendanceRecord, etc.)
a los nombres de features exactos con los que se entrenaron los modelos.

Convención: si un campo no está disponible devuelve np.nan (KNNImputer lo maneja).
"""

import numpy as np
import pandas as pd


# ---------------------------------------------------------------------------
# Helpers de mapeo
# ---------------------------------------------------------------------------

INCOME_BRACKET_TO_OCCUPATION = {
    # Proxy: mapeo de rango de ingresos al código de ocupación UCI (0-9)
    'low':         2,
    'medium_low':  4,
    'medium_high': 6,
    'high':        8,
    None:          np.nan,
}

CIVIL_STATUS_TO_INT = {
    'single':   1,
    'married':  2,
    'union':    3,
    'divorced': 4,
    'widowed':  5,
    None:       1,  # default soltero
}


# ---------------------------------------------------------------------------
# Extractor principal
# ---------------------------------------------------------------------------

class StudentFeatureExtractor:
    """
    Dado un student_id y enrollment_semester, construye el DataFrame
    de features para cada capa usando los registros de la BD.
    """

    def __init__(self, student, enrollment_semester: str):
        self.student = student
        self.semester = enrollment_semester
        self._load_records()

    def _load_records(self):
        from academic.models import AcademicRecord
        from attendance.models import AttendanceRecord
        from enrollment.models import EnrollmentRecord
        from financial.models import FinancialRecord

        # Registro del semestre actual
        self.acad = AcademicRecord.objects.filter(
            student=self.student, enrollment_semester=self.semester
        ).first()
        self.att = AttendanceRecord.objects.filter(
            student=self.student, enrollment_semester=self.semester
        ).first()
        self.fin = FinancialRecord.objects.filter(
            student=self.student, enrollment_semester=self.semester
        ).first()
        self.enr = EnrollmentRecord.objects.filter(
            student=self.student, enrollment_semester=self.semester
        ).first()

        # Registro académico del semestre anterior (para features _sem1)
        all_acad = list(
            AcademicRecord.objects.filter(student=self.student)
            .exclude(enrollment_semester=self.semester)
            .order_by('-enrollment_semester')
        )
        self.prev_acad = all_acad[0] if all_acad else None

    def has_minimum_data(self) -> bool:
        """Verifica que al menos un registro esté disponible para el semestre."""
        return any([self.acad, self.att, self.fin, self.enr])

    def _has_enrollment_context(self) -> bool:
        """
        Regla explícita de disponibilidad para la capa enrollment:
          1) Si existe EnrollmentRecord del semestre, la capa está disponible.
          2) Si no existe EnrollmentRecord, igual se habilita solo si hay contexto
             suficiente para construir señales reales:
             - edad o estado civil del estudiante, o
             - distancia/tipo de vivienda en FinancialRecord.
        """
        if self.enr:
            return True

        if self.student.age is not None or self.student.civil_status is not None:
            return True

        if self.fin and (
            self.fin.distance_to_campus_km is not None
            or self.fin.housing_type is not None
        ):
            return True

        return False

    def available_layers(self) -> list[str]:
        """Retorna las capas con datos suficientes para scoring."""
        layers = []
        if self.acad:
            layers.append('academic')
        if self.att:
            layers.append('engagement')
        if self.fin:
            layers.append('financial')
        if self._has_enrollment_context():
            layers.append('enrollment')
        return layers

    # -----------------------------------------------------------------------
    # Features por capa
    # -----------------------------------------------------------------------

    def get_academic_features(self) -> pd.DataFrame:
        """
        Features: grade_sem1, grade_sem2, enrolled_sem1, enrolled_sem2,
                  approved_sem1, approved_sem2, prev_grade,
                  approval_rate_1, approval_rate_2, grade_trend
        """
        a = self.acad
        p = self.prev_acad
        s = self.student

        grade_sem1 = p.current_avg_grade if p else np.nan
        grade_sem2 = a.current_avg_grade if a else np.nan
        enrolled_sem1 = p.credits_enrolled if p else np.nan
        enrolled_sem2 = a.credits_enrolled if a else np.nan
        approved_sem1 = p.credits_passed if p else np.nan
        approved_sem2 = a.credits_passed if a else np.nan
        prev_grade = s.admission_exam_score if s.admission_exam_score else np.nan

        approval_rate_1 = (approved_sem1 / enrolled_sem1
                           if (enrolled_sem1 and enrolled_sem1 > 0) else np.nan)
        approval_rate_2 = (approved_sem2 / enrolled_sem2
                           if (enrolled_sem2 and enrolled_sem2 > 0) else np.nan)
        grade_trend = ((grade_sem2 - grade_sem1)
                       if (not np.isnan(grade_sem1) and not np.isnan(grade_sem2)) else np.nan)

        return pd.DataFrame([{
            'grade_sem1':      grade_sem1,
            'grade_sem2':      grade_sem2,
            'enrolled_sem1':   enrolled_sem1,
            'enrolled_sem2':   enrolled_sem2,
            'approved_sem1':   approved_sem1,
            'approved_sem2':   approved_sem2,
            'prev_grade':      prev_grade,
            'approval_rate_1': approval_rate_1,
            'approval_rate_2': approval_rate_2,
            'grade_trend':     grade_trend,
        }])

    def get_engagement_features(self) -> pd.DataFrame:
        """
        Features: evaluations_sem1, evaluations_sem2, without_eval_sem1,
                  without_eval_sem2, enrolled_sem1, enrolled_sem2,
                  without_eval_rate_1, without_eval_rate_2, eval_participation_rate

        Mapeo desde AttendanceRecord:
          evaluations   ← assignment_submission_rate/100 * credits_enrolled
          without_eval  ← (1 - attendance_rate/100) * credits_enrolled
        """
        att = self.att
        a = self.acad
        p = self.prev_acad

        enrolled_sem1 = p.credits_enrolled if p else np.nan
        enrolled_sem2 = a.credits_enrolled if a else np.nan

        # Proxy: tareas entregadas ≈ evaluaciones participadas
        sub_rate = (att.assignment_submission_rate / 100.0) if att and att.assignment_submission_rate else np.nan
        att_rate = (att.attendance_rate_current / 100.0) if att else np.nan
        att_prev = (att.attendance_rate_previous / 100.0) if att and att.attendance_rate_previous else np.nan

        evaluations_sem2 = (sub_rate * enrolled_sem2
                            if (not np.isnan(sub_rate) and not np.isnan(enrolled_sem2)) else np.nan)
        evaluations_sem1 = (att_prev * enrolled_sem1
                            if (not np.isnan(att_prev) and not np.isnan(enrolled_sem1)) else np.nan)

        # Proxy: unidades sin evaluación ≈ créditos * tasa de inasistencia
        without_eval_sem2 = ((1 - att_rate) * enrolled_sem2
                             if (not np.isnan(att_rate) and not np.isnan(enrolled_sem2)) else np.nan)
        without_eval_sem1 = ((1 - att_prev) * enrolled_sem1
                             if (not np.isnan(att_prev) and not np.isnan(enrolled_sem1)) else np.nan)

        without_eval_rate_1 = (without_eval_sem1 / enrolled_sem1
                               if (not np.isnan(without_eval_sem1) and enrolled_sem1 and enrolled_sem1 > 0)
                               else np.nan)
        without_eval_rate_2 = (without_eval_sem2 / enrolled_sem2
                               if (not np.isnan(without_eval_sem2) and enrolled_sem2 and enrolled_sem2 > 0)
                               else np.nan)
        eval_participation_rate = (evaluations_sem2 / enrolled_sem2
                                   if (not np.isnan(evaluations_sem2) and enrolled_sem2 and enrolled_sem2 > 0)
                                   else np.nan)

        return pd.DataFrame([{
            'evaluations_sem1':      evaluations_sem1,
            'evaluations_sem2':      evaluations_sem2,
            'without_eval_sem1':     without_eval_sem1,
            'without_eval_sem2':     without_eval_sem2,
            'enrolled_sem1':         enrolled_sem1,
            'enrolled_sem2':         enrolled_sem2,
            'without_eval_rate_1':   without_eval_rate_1,
            'without_eval_rate_2':   without_eval_rate_2,
            'eval_participation_rate': eval_participation_rate,
        }])

    def get_financial_features(self) -> pd.DataFrame:
        """
        Features: tuition_current, has_scholarship, is_debtor,
                  mother_occupation, father_occupation, financial_risk_score

        Cuando no hay FinancialRecord se retornan NaN para que el KNNImputer
        use la distribución del entrenamiento (evita asumir riesgo=0 ó riesgo=1).
        """
        f = self.fin

        if f is None:
            # Sin registro financiero: NaN → el imputer elige el valor más probable
            return pd.DataFrame([{
                'tuition_current':      np.nan,
                'has_scholarship':      np.nan,
                'is_debtor':            np.nan,
                'mother_occupation':    np.nan,
                'father_occupation':    np.nan,
                'financial_risk_score': np.nan,
            }])

        tuition_current = 1.0 if f.tuition_payment_status == 'current' else 0.0
        has_scholarship = float(f.has_scholarship)
        is_debtor = 1.0 if f.months_overdue > 0 else 0.0
        income = f.family_income_bracket
        occupation_proxy = INCOME_BRACKET_TO_OCCUPATION.get(income, np.nan)
        financial_risk_score = max(
            0.0,
            (1 - tuition_current) + is_debtor - (has_scholarship * 0.5)
        )

        return pd.DataFrame([{
            'tuition_current':      tuition_current,
            'has_scholarship':      has_scholarship,
            'is_debtor':            is_debtor,
            'mother_occupation':    float(occupation_proxy),
            'father_occupation':    float(occupation_proxy),
            'financial_risk_score': financial_risk_score,
        }])

    def get_enrollment_features(self) -> pd.DataFrame:
        """
        Features: age_enrollment, marital_status, displaced,
                  application_order, international, special_needs, has_responsibilities
        """
        e = self.enr
        s = self.student
        f = self.fin

        age_enrollment = float(s.age) if s.age else np.nan
        marital_status = float(CIVIL_STATUS_TO_INT.get(s.civil_status, 1))
        # displaced: proxy — vive lejos o en pensión/alquiler
        housing = f.housing_type if f else None
        distance = f.distance_to_campus_km if f else None
        displaced = 1 if (distance and distance > 10) or housing in ('rental', 'pension') else 0
        # application_order: proxy — días hasta inscripción / 10 (rango aprox 1-9)
        days = e.days_to_enrollment if e else np.nan
        application_order = min(9, max(1, int(days / 10))) if not np.isnan(days) else np.nan
        international = 0
        special_needs = 0
        has_responsibilities = int(s.has_dependents)

        return pd.DataFrame([{
            'age_enrollment':      age_enrollment,
            'marital_status':      marital_status,
            'displaced':           float(displaced),
            'application_order':   float(application_order) if not np.isnan(application_order) else np.nan,
            'international':       float(international),
            'special_needs':       float(special_needs),
            'has_responsibilities': float(has_responsibilities),
        }])

    def get_features_for_layer(self, layer_name: str) -> pd.DataFrame:
        dispatch = {
            'academic':   self.get_academic_features,
            'engagement': self.get_engagement_features,
            'financial':  self.get_financial_features,
            'enrollment': self.get_enrollment_features,
        }
        if layer_name not in dispatch:
            raise ValueError(f"Capa desconocida: {layer_name}")
        return dispatch[layer_name]()
