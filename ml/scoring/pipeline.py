"""
Pipeline de scoring en producción.

Flujo por estudiante:
  1. Cargar registros del semestre desde BD
  2. Extraer features por capa (StudentFeatureExtractor)
  3. Puntuar cada capa disponible (scorer.score_single_layer)
  4. Agregar scores en StudentRiskProfile
  5. Guardar StudentLayerScore + StudentRiskProfile en BD
  6. Generar Alert si risk_level >= medium
"""

from django.utils import timezone

from .feature_extractor import StudentFeatureExtractor
from .scorer import aggregate_risk_scores, score_single_layer


def score_student(student, enrollment_semester: str, verbose: bool = False) -> dict:
    """
    Ejecuta el scoring completo para un estudiante en un semestre dado.

    Returns:
        dict con risk_profile, layer_scores y alert (o None si no aplica).
    """
    log = print if verbose else lambda *a, **kw: None
    log(f"\n[Scoring] {student.student_id} | {enrollment_semester}")

    extractor = StudentFeatureExtractor(student, enrollment_semester)

    if not extractor.has_minimum_data():
        log("  Sin datos para este semestre — skip")
        return {'status': 'no_data'}

    available = extractor.available_layers()
    log(f"  Capas disponibles: {available}")

    # Cargar modelos activos de la BD
    from ml.models import AnomalyLayer, LayerModel, StudentLayerScore, StudentRiskProfile

    layer_results = {}

    for layer_name in available:
        try:
            layer_obj = AnomalyLayer.objects.get(name=layer_name, is_active=True)
            layer_model = LayerModel.objects.get(layer=layer_obj, is_active=True)
        except (AnomalyLayer.DoesNotExist, LayerModel.DoesNotExist):
            log(f"  [{layer_name}] Sin modelo activo — skip")
            continue

        features_df = extractor.get_features_for_layer(layer_name)
        result = score_single_layer(features_df, layer_model)
        result['weight'] = layer_obj.weight
        layer_results[layer_name] = result

        log(f"  [{layer_name}] cluster={result['cluster_id']} "
            f"struct={result['cluster_risk_score']:.2f} "
            f"anom={result['anomaly_score']:.2f} "
            f"final={result['final_layer_score']:.2f} "
            f"trigger={result['trigger_type']}")

        # Guardar StudentLayerScore (upsert por semestre)
        StudentLayerScore.objects.update_or_create(
            student=student,
            layer=layer_obj,
            enrollment_semester=enrollment_semester,
            defaults={
                'cluster_profile':    result['cluster_profile'],
                'cluster_risk_score': result['cluster_risk_score'],
                'anomaly_score':      result['anomaly_score'],
                'final_layer_score':  result['final_layer_score'],
                'trigger_type':       result['trigger_type'],
            },
        )

    if not layer_results:
        log("  Sin modelos activos para ninguna capa")
        return {'status': 'no_models'}

    # Agregar scores globales
    aggregated = aggregate_risk_scores(layer_results)
    log(f"  GLOBAL → score={aggregated['total_risk_score']:.2f} "
        f"level={aggregated['risk_level'].upper()} "
        f"triggered={aggregated['triggered_layer_names']}")

    # Guardar StudentRiskProfile (upsert)
    risk_profile, created = StudentRiskProfile.objects.update_or_create(
        student=student,
        enrollment_semester=enrollment_semester,
        defaults={
            'total_risk_score': aggregated['total_risk_score'],
            'risk_level':       aggregated['risk_level'],
        },
    )
    # Actualizar capas disparadas
    triggered_layers = AnomalyLayer.objects.filter(
        name__in=aggregated['triggered_layer_names']
    )
    risk_profile.triggered_layers.set(triggered_layers)

    # Generar Alert si aplica — pasar trigger_context para reglas de acción
    trigger_context = {
        name: data['trigger_type']
        for name, data in layer_results.items()
        if data.get('trigger_type', 'none') != 'none'
    }
    alert = _generate_alert_if_needed(
        student, risk_profile, enrollment_semester, trigger_context
    )

    return {
        'status':       'ok',
        'risk_level':   aggregated['risk_level'],
        'risk_score':   aggregated['total_risk_score'],
        'risk_profile': risk_profile,
        'alert':        alert,
    }


def score_all_students(enrollment_semester: str, verbose: bool = True) -> dict:
    """
    Puntúa todos los estudiantes que tienen registros en el semestre dado.
    Retorna un resumen con conteos por risk_level.
    """
    from students.models import Student

    students = Student.objects.filter(
        academic_records__enrollment_semester=enrollment_semester
    ).distinct()

    total = students.count()
    summary = {'low': 0, 'medium': 0, 'high': 0, 'critical': 0, 'no_data': 0}

    for i, student in enumerate(students, 1):
        if verbose:
            print(f"[{i}/{total}] {student.student_id}", end=' ')
        result = score_student(student, enrollment_semester, verbose=False)
        level = result.get('risk_level', 'no_data')
        summary[level] = summary.get(level, 0) + 1
        if verbose:
            print(f"→ {level}")

    return summary


# ---------------------------------------------------------------------------
# Generación de alertas
# ---------------------------------------------------------------------------

def _generate_alert_if_needed(student, risk_profile, enrollment_semester, trigger_context=None):
    """
    Crea o actualiza una alerta si el risk_level es medium o superior.

    Reglas de actualización:
      - Si la alerta NO existe: se crea con status='new', suggested_action y trigger_context.
      - Si la alerta YA existe: se actualizan risk_profile, risk_level y trigger_context,
        pero el status NO se resetea para no destruir el progreso de intervención en curso.
      - Si la alerta resuelta/descartada reaparece con nivel mayor: se reactiva a 'new'.
    """
    from alerts.decisions import build_suggested_action
    from alerts.models import Alert
    from django.utils import timezone

    if risk_profile.risk_level == 'low':
        # Si el riesgo bajó a low, auto-resolver cualquier alerta activa previa
        active_alert = Alert.objects.filter(
            student=student,
            enrollment_semester=enrollment_semester,
            status__in=('new', 'in_review'),
        ).first()
        if active_alert:
            active_alert.risk_level  = 'low'
            active_alert.risk_profile = risk_profile
            active_alert.status      = 'resolved'
            active_alert.reviewed_at = timezone.now()
            active_alert.notes       = (
                (active_alert.notes + '\n' if active_alert.notes else '') +
                'Auto-resuelta: riesgo recalculado como bajo.'
            )
            active_alert.save(update_fields=[
                'risk_level', 'risk_profile', 'status', 'reviewed_at', 'notes',
            ])
        return None

    trigger_context = trigger_context or {}
    triggered_layer_names = list(
        risk_profile.triggered_layers.values_list('name', flat=True)
    )

    existing = Alert.objects.filter(
        student=student,
        enrollment_semester=enrollment_semester,
    ).first()

    if existing is None:
        # Primera vez: crear con acción sugerida completa
        suggested = build_suggested_action(
            risk_level=risk_profile.risk_level,
            trigger_context=trigger_context,
            triggered_layers=triggered_layer_names,
        )
        return Alert.objects.create(
            student=student,
            enrollment_semester=enrollment_semester,
            risk_profile=risk_profile,
            risk_level=risk_profile.risk_level,
            trigger_context=trigger_context,
            suggested_action=suggested,
            status='new',
        )

    # Alerta existente: actualizar datos de riesgo sin tocar status
    existing.risk_profile    = risk_profile
    existing.risk_level      = risk_profile.risk_level
    existing.trigger_context = trigger_context
    fields_to_save = ['risk_profile', 'risk_level', 'trigger_context']

    # Reactivar solo si estaba cerrada y el riesgo volvió a nivel relevante
    if existing.status in ('resolved', 'dismissed'):
        existing.status           = 'new'
        existing.reviewed_at      = None
        existing.reviewed_by      = None
        existing.suggested_action = build_suggested_action(
            risk_level=risk_profile.risk_level,
            trigger_context=trigger_context,
            triggered_layers=triggered_layer_names,
        )
        fields_to_save += ['status', 'reviewed_at', 'reviewed_by', 'suggested_action']

    existing.save(update_fields=fields_to_save)
    return existing
