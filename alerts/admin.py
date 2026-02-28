from django.contrib import admin
from django.utils import timezone
from django.utils.html import format_html

from .decisions import get_decision_for_alert, get_next_action_for_outcome
from .models import Alert, InterventionLog


# ---------------------------------------------------------------------------
# Paletas de colores para badges
# ---------------------------------------------------------------------------

RISK_COLORS = {
    'low':      '#28a745',
    'medium':   '#fd7e14',
    'high':     '#dc3545',
    'critical': '#6f0000',
}

STATUS_COLORS = {
    'new':       '#007bff',
    'in_review': '#fd7e14',
    'resolved':  '#28a745',
    'dismissed': '#6c757d',
}


# ---------------------------------------------------------------------------
# Inline: intervenciones dentro del detalle de una alerta
# ---------------------------------------------------------------------------

class InterventionLogInline(admin.TabularInline):
    model = InterventionLog
    extra = 1
    fields = ('contact_date', 'contacted_by', 'outcome', 'notes')
    ordering = ('-contact_date',)
    verbose_name = 'Intervención'
    verbose_name_plural = 'Intervenciones registradas'


# ---------------------------------------------------------------------------
# Admin: Alertas
# ---------------------------------------------------------------------------

@admin.register(Alert)
class AlertAdmin(admin.ModelAdmin):

    list_display = (
        'student_id_display',
        'career_code_display',
        'enrollment_semester',
        'risk_level_badge',
        'urgency_badge',
        'status_badge',
        'triggered_layers_display',
        'created_at',
        'reviewed_by',
    )
    list_filter  = ('risk_level', 'status', 'enrollment_semester')
    search_fields = ('student__student_id', 'student__career_code', 'notes')
    ordering     = ('-created_at',)

    readonly_fields = (
        'student',
        'risk_profile',
        'risk_level',
        'enrollment_semester',
        'created_at',
        'reviewed_at',
        'suggested_action',
        'trigger_context_display',
        'decision_panel',
    )

    fieldsets = (
        ('Estudiante en Riesgo', {
            'fields': ('student', 'enrollment_semester', 'risk_level', 'risk_profile'),
        }),
        ('Acción Sugerida por IRA', {
            'fields': ('suggested_action', 'trigger_context_display'),
            'description': (
                'Generada automáticamente al crear la alerta. '
                'Combina el nivel de riesgo, el tipo de señal (estructural/conductual) '
                'y las capas activadas.'
            ),
        }),
        ('Decisión en Tiempo Real', {
            'fields': ('decision_panel',),
            'classes': ('collapse',),
            'description': 'Recalculada con las reglas actuales del motor IRA.',
        }),
        ('Gestión de la Alerta', {
            'fields': ('status', 'reviewed_by', 'reviewed_at', 'notes'),
        }),
    )

    inlines = [InterventionLogInline]

    actions = ['action_mark_in_review', 'action_resolve', 'action_dismiss']

    # ---- Columnas enriquecidas ------------------------------------------------

    def student_id_display(self, obj):
        return obj.student.student_id
    student_id_display.short_description = 'ID Estudiante'
    student_id_display.admin_order_field = 'student__student_id'

    def career_code_display(self, obj):
        return obj.student.career_code
    career_code_display.short_description = 'Carrera'
    career_code_display.admin_order_field = 'student__career_code'

    def risk_level_badge(self, obj):
        color = RISK_COLORS.get(obj.risk_level, '#333')
        label = obj.get_risk_level_display()
        return format_html(
            '<span style="background:{};color:white;padding:2px 10px;'
            'border-radius:4px;font-weight:bold;font-size:0.85em">{}</span>',
            color, label,
        )
    risk_level_badge.short_description = 'Nivel de Riesgo'
    risk_level_badge.admin_order_field = 'risk_level'

    def urgency_badge(self, obj):
        from .decisions import RISK_DECISION_MAP
        d = RISK_DECISION_MAP.get(obj.risk_level, {})
        sla   = d.get('sla_days', '?')
        label = d.get('urgency_label', '?')
        return format_html('<span title="SLA: {} día(s)">{}</span>', sla, label)
    urgency_badge.short_description = 'Urgencia'

    def status_badge(self, obj):
        color = STATUS_COLORS.get(obj.status, '#333')
        label = obj.get_status_display()
        return format_html(
            '<span style="color:{};font-weight:bold">{}</span>',
            color, label,
        )
    status_badge.short_description = 'Estado'
    status_badge.admin_order_field = 'status'

    def trigger_context_display(self, obj):
        """Muestra el trigger_context como tabla HTML legible."""
        ctx = obj.trigger_context or {}
        if not ctx:
            return '—'
        trigger_labels = {
            'both':       ('Ambas señales', RISK_COLORS['critical']),
            'structural': ('Estructural',   RISK_COLORS['high']),
            'behavioral': ('Conductual',    RISK_COLORS['medium']),
            'none':       ('Sin riesgo',    '#6c757d'),
        }
        rows = []
        for layer, ttype in ctx.items():
            label, color = trigger_labels.get(ttype, (ttype, '#333'))
            rows.append(
                f'<tr><td style="padding:3px 10px">{layer}</td>'
                f'<td style="padding:3px 10px;color:{color};font-weight:bold">{label}</td></tr>'
            )
        return format_html(
            '<table style="border-collapse:collapse">{}</table>',
            ''.join(rows),
        )
    trigger_context_display.short_description = 'Señales por Capa'

    def triggered_layers_display(self, obj):
        try:
            names = list(obj.risk_profile.triggered_layers.values_list('display_name', flat=True))
            return ', '.join(names) if names else '—'
        except Exception:
            return '—'
    triggered_layers_display.short_description = 'Capas Activadas'

    # ---- Panel de decisiones (campo readonly enriquecido) --------------------

    def decision_panel(self, obj):
        """Muestra las recomendaciones del motor de decisiones en formato HTML."""
        try:
            d = get_decision_for_alert(obj)
        except Exception as exc:
            return format_html('<em>No se pudo calcular: {}</em>', str(exc))

        rows = [
            f'<tr style="background:#f9f9f9"><td style="padding:6px 12px;font-weight:bold;width:200px">Prioridad</td>'
            f'<td style="padding:6px 12px">{d["urgency_label"]} — P{d["priority"]}</td></tr>',

            f'<tr><td style="padding:6px 12px;font-weight:bold">SLA</td>'
            f'<td style="padding:6px 12px">{d["sla_days"]} día(s) para primera acción</td></tr>',

            f'<tr style="background:#f9f9f9"><td style="padding:6px 12px;font-weight:bold">Acción Inicial</td>'
            f'<td style="padding:6px 12px">{d["initial_action"]}</td></tr>',
        ]

        if d['triggered_layers']:
            layers_html = ', '.join(d['triggered_layers'])
            rows.append(
                f'<tr><td style="padding:6px 12px;font-weight:bold">Capas Disparadas</td>'
                f'<td style="padding:6px 12px">{layers_html}</td></tr>'
            )

        if d['layer_actions']:
            items = ''.join(f'<li style="margin:4px 0">{a}</li>' for a in d['layer_actions'])
            rows.append(
                f'<tr style="background:#f9f9f9"><td style="padding:6px 12px;font-weight:bold;vertical-align:top">Acciones por Capa</td>'
                f'<td style="padding:6px 12px"><ul style="margin:0;padding-left:18px">{items}</ul></td></tr>'
            )

        table = (
            '<table style="border-collapse:collapse;width:100%;border:1px solid #ddd">'
            + ''.join(rows)
            + '</table>'
        )
        return format_html(table)

    decision_panel.short_description = 'Recomendaciones del Motor IRA'

    # ---- Acciones masivas ---------------------------------------------------

    @admin.action(description='Marcar seleccionadas como En revisión')
    def action_mark_in_review(self, request, queryset):
        updated = queryset.filter(status='new').update(
            status='in_review',
            reviewed_by=request.user,
            reviewed_at=timezone.now(),
        )
        self.message_user(request, f'{updated} alerta(s) marcadas como En revisión.')

    @admin.action(description='Resolver alertas seleccionadas')
    def action_resolve(self, request, queryset):
        updated = queryset.exclude(status='resolved').update(
            status='resolved',
            reviewed_by=request.user,
            reviewed_at=timezone.now(),
        )
        self.message_user(request, f'{updated} alerta(s) marcadas como Resueltas.')

    @admin.action(description='Descartar alertas seleccionadas')
    def action_dismiss(self, request, queryset):
        updated = queryset.exclude(status='dismissed').update(
            status='dismissed',
            reviewed_by=request.user,
            reviewed_at=timezone.now(),
        )
        self.message_user(request, f'{updated} alerta(s) descartadas.')


# ---------------------------------------------------------------------------
# Admin: Registro de Intervenciones
# ---------------------------------------------------------------------------

@admin.register(InterventionLog)
class InterventionLogAdmin(admin.ModelAdmin):

    list_display = (
        'alert_student',
        'alert_risk_badge',
        'contact_date',
        'contacted_by',
        'outcome_display',
        'next_action_display',
        'created_at',
    )
    list_filter  = ('outcome', 'contact_date')
    search_fields = ('alert__student__student_id', 'notes', 'contacted_by__username')
    ordering     = ('-contact_date',)
    readonly_fields = ('created_at', 'next_action_display')

    def alert_student(self, obj):
        return obj.alert.student.student_id
    alert_student.short_description = 'Estudiante'

    def alert_risk_badge(self, obj):
        color = RISK_COLORS.get(obj.alert.risk_level, '#333')
        label = obj.alert.get_risk_level_display()
        return format_html(
            '<span style="color:{};font-weight:bold">{}</span>', color, label
        )
    alert_risk_badge.short_description = 'Nivel de Riesgo'

    def outcome_display(self, obj):
        return obj.get_outcome_display()
    outcome_display.short_description = 'Resultado'

    def next_action_display(self, obj):
        return get_next_action_for_outcome(obj.outcome)
    next_action_display.short_description = 'Próximo Paso Recomendado'
