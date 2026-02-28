"""
Motor de decisiones del sistema IRA.

Dado un nivel de riesgo, las capas disparadas y el tipo de trigger
(structural | behavioral | both), determina:
  - Quién es responsable de gestionar la alerta
  - Qué acciones concretas recomendar
  - Cuánto tiempo hay para actuar (SLA, ajustado por tipo de trigger)
  - Qué hacer después de cada resultado de intervención

Roles de usuario (users.models.User.role):
  1 = Administrador
  2 = Coordinador Académico
  3 = Consejero
  4 = Docente
"""


# ---------------------------------------------------------------------------
# Flujo de decisión por nivel de riesgo
# ---------------------------------------------------------------------------

RISK_DECISION_MAP = {
    'medium': {
        'priority':            3,
        'sla_days':            5,
        'urgency_label':       'Normal',
        'responsible_roles':   [3],          # Consejero
        'initial_action': (
            'Contactar al estudiante por teléfono o correo electrónico. '
            'Registrar el contacto y el resultado en el sistema.'
        ),
        'escalation_outcomes': ['no_answer'],
    },
    'high': {
        'priority':            2,
        'sla_days':            2,
        'urgency_label':       'Urgente',
        'responsible_roles':   [3, 2],       # Consejero + Coordinador Académico
        'initial_action': (
            'Contacto prioritario. Agendar reunión presencial con el estudiante '
            'dentro de 48 horas. Notificar al Coordinador Académico.'
        ),
        'escalation_outcomes': ['no_change', 'no_answer'],
    },
    'critical': {
        'priority':            1,
        'sla_days':            1,
        'urgency_label':       'Crítico',
        'responsible_roles':   [2, 1],       # Coordinador Académico + Administrador
        'initial_action': (
            'Protocolo de emergencia. Contactar a la familia inmediatamente. '
            'Evaluar derivación a apoyo psicológico. '
            'Reunión de crisis en las próximas 24 horas.'
        ),
        'escalation_outcomes': ['no_change', 'no_answer'],
    },
}


# ---------------------------------------------------------------------------
# Reglas adicionales por tipo de trigger dominante
# ---------------------------------------------------------------------------
# El trigger_type se evalúa capa por capa. El tipo "dominante" de la alerta es:
#   - "both"       si alguna capa tiene ambas señales activas (más urgente)
#   - "structural" si todas las capas activas son solo estructurales
#   - "behavioral" si todas las capas activas son solo conductuales

TRIGGER_RULE_MAP = {
    'both': {
        # Ambas señales activas → reducir SLA y exigir seguimiento semanal
        'sla_modifier':  -1,
        'extra_action': (
            'ALERTA COMBINADA: señal estructural Y conductual activas simultáneamente. '
            'Contacto obligatorio en máx. 24 horas. Seguimiento semanal hasta resolución.'
        ),
    },
    'structural': {
        'sla_modifier':  0,
        'extra_action': (
            'Riesgo estructural persistente (patrón de clúster de alto riesgo). '
            'Evaluar plan de mejora académica sostenida a largo plazo.'
        ),
    },
    'behavioral': {
        'sla_modifier':  0,
        'extra_action': (
            'Cambio conductual reciente detectado (anomalía de comportamiento). '
            'Identificar el factor desencadenante: personal, laboral o familiar.'
        ),
    },
}


# ---------------------------------------------------------------------------
# Acciones recomendadas por capa disparada
# ---------------------------------------------------------------------------

LAYER_ACTION_MAP = {
    'academic': [
        'Revisar historial de notas y materias reprobadas con el estudiante.',
        'Coordinar reunión con el asesor académico de la carrera.',
        'Evaluar plan de nivelación o tutoría académica.',
        'Verificar si hay materias a repetir y el impacto en la carga horaria.',
    ],
    'engagement': [
        'Realizar sesión motivacional individual con el consejero.',
        'Verificar acceso y uso de la plataforma educativa (LMS).',
        'Indagar causas de las inasistencias recientes.',
        'Evaluar posible desconexión emocional o personal del estudiante.',
    ],
    'financial': [
        'Verificar estado de pagos, deudas y meses de atraso.',
        'Explorar opciones de beca, descuento o plan de pago especial.',
        'Consultar situación laboral: si trabaja y cuántas horas semanales.',
        'Verificar continuidad del apoyo económico familiar.',
    ],
    'enrollment': [
        'Sesión de orientación vocacional y motivación de carrera.',
        'Revisar historial de cambios de carrera o intentos de baja anteriores.',
        'Consultar intenciones de continuidad en la universidad.',
        'Verificar si existen brechas de inscripción o cambios recientes de modalidad.',
    ],
}


# ---------------------------------------------------------------------------
# Próximo paso recomendado según resultado de intervención
# ---------------------------------------------------------------------------

OUTCOME_NEXT_ACTION = {
    'commitment': (
        'El estudiante asumió compromisos. '
        'Programar seguimiento en 30 días y documentar los acuerdos alcanzados.'
    ),
    'no_change': (
        'El estudiante no mostró disposición al cambio. '
        'Escalar al Coordinador Académico e iniciar un plan de intervención de nivel superior.'
    ),
    'no_answer': (
        'Sin respuesta del estudiante. '
        'Intentar contactar al familiar o contacto de emergencia registrado. '
        'Si tampoco responde, escalar la alerta y documentar todos los intentos realizados.'
    ),
    'not_applicable': (
        'Intervención no aplicable en este contacto. '
        'Registrar el motivo con detalle y evaluar si corresponde cerrar o mantener activa la alerta.'
    ),
}


# ---------------------------------------------------------------------------
# Helpers internos
# ---------------------------------------------------------------------------

def _dominant_trigger(trigger_context: dict) -> str | None:
    """
    Determina el tipo de trigger dominante de la alerta.

    Args:
        trigger_context: dict {layer_name: trigger_type} con capas activas.

    Returns:
        'both' | 'structural' | 'behavioral' | None
    """
    types = set(trigger_context.values()) - {'none'}
    if not types:
        return None
    if 'both' in types or (('structural' in types) and ('behavioral' in types)):
        return 'both'
    if 'structural' in types:
        return 'structural'
    return 'behavioral'


# ---------------------------------------------------------------------------
# Funciones principales del motor
# ---------------------------------------------------------------------------

def get_decision_for_alert(alert) -> dict:
    """
    Retorna el contexto de decisión completo para una alerta.

    Incorpora:
      - Reglas base por nivel de riesgo (RISK_DECISION_MAP)
      - Ajuste de SLA y acción extra según trigger dominante (TRIGGER_RULE_MAP)
      - Acciones específicas de cada capa disparada (LAYER_ACTION_MAP)

    Args:
        alert: instancia de alerts.models.Alert (con risk_profile accesible).

    Returns:
        dict con:
          - priority, sla_days, urgency_label, responsible_roles
          - initial_action, extra_action (por trigger_type)
          - layer_actions (por capa disparada)
          - triggered_layers, dominant_trigger
    """
    risk_level = alert.risk_level
    decision   = RISK_DECISION_MAP.get(risk_level, RISK_DECISION_MAP['medium'])

    # Capas disparadas (desde risk_profile M2M)
    try:
        triggered_layers = list(
            alert.risk_profile.triggered_layers.values_list('name', flat=True)
        )
    except Exception:
        triggered_layers = []

    # Tipo de trigger dominante (desde trigger_context guardado en la alerta)
    trigger_context  = getattr(alert, 'trigger_context', None) or {}
    dominant_trigger = _dominant_trigger(trigger_context)
    trigger_rule     = TRIGGER_RULE_MAP.get(dominant_trigger, {})

    # SLA ajustado (no puede ser < 1 día)
    sla_days = max(1, decision['sla_days'] + trigger_rule.get('sla_modifier', 0))

    # Acciones específicas por capa disparada
    layer_actions = []
    for layer_name in triggered_layers:
        layer_actions.extend(LAYER_ACTION_MAP.get(layer_name, []))

    return {
        'priority':          decision['priority'],
        'sla_days':          sla_days,
        'urgency_label':     decision['urgency_label'],
        'responsible_roles': decision['responsible_roles'],
        'initial_action':    decision['initial_action'],
        'extra_action':      trigger_rule.get('extra_action', ''),
        'layer_actions':     layer_actions,
        'triggered_layers':  triggered_layers,
        'dominant_trigger':  dominant_trigger,
    }


def build_suggested_action(risk_level: str, trigger_context: dict, triggered_layers: list[str]) -> str:
    """
    Genera el texto de acción sugerida para guardar en Alert.suggested_action.

    Se llama una sola vez al crear la alerta. Combina:
      - Acción inicial del nivel de riesgo
      - Acción extra según trigger dominante
      - Primeras acciones de cada capa disparada (máx. 2 por capa)

    Args:
        risk_level:      'medium' | 'high' | 'critical'
        trigger_context: dict {layer_name: trigger_type}
        triggered_layers: lista de nombres de capas activadas

    Returns:
        Texto plano con la acción sugerida completa.
    """
    decision = RISK_DECISION_MAP.get(risk_level, RISK_DECISION_MAP['medium'])
    lines    = [decision['initial_action']]

    dominant     = _dominant_trigger(trigger_context)
    trigger_rule = TRIGGER_RULE_MAP.get(dominant, {})
    if trigger_rule.get('extra_action'):
        lines.append(trigger_rule['extra_action'])

    for layer_name in triggered_layers:
        layer_acts = LAYER_ACTION_MAP.get(layer_name, [])
        lines.extend(layer_acts[:2])  # máx. 2 acciones por capa en el resumen

    return '\n'.join(f'• {line}' for line in lines)


def get_next_action_for_outcome(outcome: str) -> str:
    """
    Retorna la acción recomendada después de registrar un resultado de intervención.

    Args:
        outcome: 'commitment' | 'no_change' | 'no_answer' | 'not_applicable'
    """
    return OUTCOME_NEXT_ACTION.get(outcome, 'Evaluar la situación y definir el próximo paso.')


def should_escalate(alert, latest_outcome: str) -> bool:
    """
    Determina si una alerta debe ser escalada según nivel de riesgo y resultado.
    """
    decision = RISK_DECISION_MAP.get(alert.risk_level, {})
    return latest_outcome in decision.get('escalation_outcomes', [])


def get_priority_order(risk_level: str) -> int:
    """Retorna número de prioridad para ordenamiento (1 = más urgente)."""
    decision = RISK_DECISION_MAP.get(risk_level)
    return decision['priority'] if decision else 4
