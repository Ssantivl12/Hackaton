"""
Capa de servicio para el ciclo de vida de alertas del sistema IRA.

Centraliza las transiciones de estado, el procesamiento de resultados
de intervenciones y la consulta de alertas por rol/prioridad.
"""

from django.utils import timezone

from .decisions import (
    get_decision_for_alert,
    get_next_action_for_outcome,
    get_priority_order,
    should_escalate,
)


# ---------------------------------------------------------------------------
# Consultas de alertas
# ---------------------------------------------------------------------------

def get_pending_alerts(
    risk_level: str | None = None,
    enrollment_semester: str | None = None,
    status: str | None = None,
):
    """
    Retorna alertas activas (new o in_review), ordenadas por prioridad.

    Args:
        risk_level: filtrar por nivel ('medium' | 'high' | 'critical').
        enrollment_semester: filtrar por semestre (ej. '2024-I').
        status: filtrar por estado ('new' | 'in_review'). Si es None, devuelve ambos.

    Returns:
        Lista de objetos Alert ordenada por prioridad descendente y fecha.
    """
    from .models import Alert

    statuses = [status] if status else ['new', 'in_review']
    qs = (
        Alert.objects
        .filter(status__in=statuses)
        .select_related('student', 'risk_profile', 'reviewed_by')
        .prefetch_related('risk_profile__triggered_layers')
    )

    if risk_level:
        qs = qs.filter(risk_level=risk_level)
    if enrollment_semester:
        qs = qs.filter(enrollment_semester=enrollment_semester)

    return sorted(qs, key=lambda a: (get_priority_order(a.risk_level), a.created_at))


def get_alerts_for_semester_summary(enrollment_semester: str) -> dict:
    """
    Retorna un resumen de alertas por nivel de riesgo para un semestre dado.

    Returns:
        dict con conteos: {'critical': N, 'high': N, 'medium': N, 'total': N}
    """
    from .models import Alert

    qs = Alert.objects.filter(enrollment_semester=enrollment_semester)
    summary = {
        'critical': qs.filter(risk_level='critical').count(),
        'high':     qs.filter(risk_level='high').count(),
        'medium':   qs.filter(risk_level='medium').count(),
    }
    summary['total'] = sum(summary.values())
    return summary


# ---------------------------------------------------------------------------
# Transiciones de estado de alerta
# ---------------------------------------------------------------------------

def mark_in_review(alert, reviewed_by) -> bool:
    """
    Transiciona la alerta de 'new' a 'in_review'.

    Returns:
        True si se realizó la transición, False si ya estaba en otro estado.
    """
    if alert.status != 'new':
        return False

    alert.status = 'in_review'
    alert.reviewed_by = reviewed_by
    alert.reviewed_at = timezone.now()
    alert.save(update_fields=['status', 'reviewed_by', 'reviewed_at'])
    return True


def resolve_alert(alert, reviewed_by, notes: str = '') -> None:
    """Marca la alerta como resuelta."""
    alert.status = 'resolved'
    alert.reviewed_by = reviewed_by
    alert.reviewed_at = timezone.now()
    if notes:
        alert.notes = (alert.notes + '\n' + notes).strip() if alert.notes else notes
    alert.save(update_fields=['status', 'reviewed_by', 'reviewed_at', 'notes'])


def dismiss_alert(alert, reviewed_by, notes: str = '') -> None:
    """Descarta la alerta (no requiere intervención)."""
    alert.status = 'dismissed'
    alert.reviewed_by = reviewed_by
    alert.reviewed_at = timezone.now()
    if notes:
        alert.notes = (alert.notes + '\n' + notes).strip() if alert.notes else notes
    alert.save(update_fields=['status', 'reviewed_by', 'reviewed_at', 'notes'])


# ---------------------------------------------------------------------------
# Procesamiento de resultados de intervención
# ---------------------------------------------------------------------------

def process_intervention_outcome(alert, intervention_log) -> dict:
    """
    Evalúa el resultado de una intervención y determina el próximo paso.

    Args:
        alert: instancia de Alert.
        intervention_log: instancia de InterventionLog con outcome registrado.

    Returns:
        dict con:
          - next_action (str): acción recomendada tras el resultado.
          - should_escalate (bool): True si se recomienda escalar la alerta.
    """
    outcome = intervention_log.outcome
    return {
        'next_action':     get_next_action_for_outcome(outcome),
        'should_escalate': should_escalate(alert, outcome),
    }


def get_full_decision_context(alert) -> dict:
    """
    Combina la decisión del motor con el estado actual de la alerta.

    Útil para mostrar en dashboards o reportes el contexto completo.

    Returns:
        dict con decision (del motor) + última intervención + próximo paso.
    """
    decision = get_decision_for_alert(alert)

    latest_intervention = (
        alert.interventions
        .order_by('-contact_date', '-created_at')
        .first()
    )

    next_action = None
    should_esc = False

    if latest_intervention:
        result = process_intervention_outcome(alert, latest_intervention)
        next_action = result['next_action']
        should_esc = result['should_escalate']
    else:
        next_action = decision['initial_action']

    return {
        'decision':            decision,
        'latest_intervention': latest_intervention,
        'next_action':         next_action,
        'should_escalate':     should_esc,
    }
