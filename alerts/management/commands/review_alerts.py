"""
Management command: review_alerts

Muestra las alertas pendientes del sistema IRA agrupadas por prioridad
(critical > high > medium), con las recomendaciones del motor de decisiones.

Uso:
    python manage.py review_alerts
    python manage.py review_alerts --semester 2024-I
    python manage.py review_alerts --level critical
    python manage.py review_alerts --status new
    python manage.py review_alerts --summary
"""

from django.core.management.base import BaseCommand

from alerts.decisions import RISK_DECISION_MAP, get_decision_for_alert
from alerts.models import Alert


LEVEL_LABELS = {
    'critical': 'CRÍTICO',
    'high':     'ALTO',
    'medium':   'MEDIO',
}


class Command(BaseCommand):
    help = 'Lista las alertas pendientes del sistema IRA agrupadas por prioridad.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--semester',
            type=str,
            default=None,
            help='Filtrar por semestre (ej: 2024-I)',
        )
        parser.add_argument(
            '--level',
            type=str,
            choices=['medium', 'high', 'critical'],
            default=None,
            help='Mostrar solo alertas de un nivel específico',
        )
        parser.add_argument(
            '--status',
            type=str,
            choices=['new', 'in_review'],
            default=None,
            help='Filtrar por estado (default: new + in_review)',
        )
        parser.add_argument(
            '--summary',
            action='store_true',
            help='Mostrar solo el resumen por nivel, sin el detalle de cada alerta',
        )

    def handle(self, *args, **options):
        statuses = [options['status']] if options['status'] else ['new', 'in_review']

        qs = (
            Alert.objects
            .filter(status__in=statuses)
            .select_related('student', 'risk_profile')
            .prefetch_related('risk_profile__triggered_layers')
        )

        if options['semester']:
            qs = qs.filter(enrollment_semester=options['semester'])

        if options['level']:
            qs = qs.filter(risk_level=options['level'])

        total = qs.count()

        if total == 0:
            self.stdout.write(self.style.SUCCESS('\nNo hay alertas pendientes con los filtros aplicados.\n'))
            return

        self.stdout.write(
            self.style.MIGRATE_HEADING(f'\n=== SISTEMA IRA — Alertas Pendientes: {total} ===\n')
        )

        # Resumen global por nivel
        for level in ['critical', 'high', 'medium']:
            count = qs.filter(risk_level=level).count()
            if count:
                sla = RISK_DECISION_MAP[level]['sla_days']
                label = LEVEL_LABELS[level]
                self.stdout.write(f'  {label}: {count} alerta(s) — SLA {sla} día(s)')

        if options['summary']:
            self.stdout.write('')
            return

        # Detalle por nivel de riesgo
        for level in ['critical', 'high', 'medium']:
            level_qs = qs.filter(risk_level=level).order_by('-created_at')
            if not level_qs.exists():
                continue

            label = LEVEL_LABELS[level]
            count = level_qs.count()
            self.stdout.write(
                self.style.ERROR(f'\n[{label}] — {count} alerta(s)')
            )
            self.stdout.write('─' * 65)

            for alert in level_qs:
                d = get_decision_for_alert(alert)
                layers = ', '.join(d['triggered_layers']) if d['triggered_layers'] else '—'

                self.stdout.write(
                    f'  • [{alert.status.upper():10s}] '
                    f'{alert.student.student_id:15s} | '
                    f'{alert.student.career_code:10s} | '
                    f'Sem: {alert.enrollment_semester}'
                )
                self.stdout.write(f'    Capas activas : {layers}')
                self.stdout.write(f'    SLA           : {d["sla_days"]} día(s)')
                self.stdout.write(f'    Acción inicial: {d["initial_action"]}')

                # Mostrar acciones por capa si hay
                if d['layer_actions']:
                    self.stdout.write('    Acciones:')
                    for action in d['layer_actions']:
                        self.stdout.write(f'      - {action}')

                self.stdout.write('')

        self.stdout.write(
            self.style.WARNING(
                'Gestione las alertas desde el panel de administración de Django '
                'o usando alerts.service para integraciones programáticas.\n'
            )
        )
