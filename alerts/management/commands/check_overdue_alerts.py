"""
Management command: check_overdue_alerts

Detecta alertas que superaron su SLA sin ser atendidas y las escala
automáticamente según las reglas del motor de decisiones IRA.

Comportamiento por nivel de riesgo:
  - critical (SLA 1d): new → in_review + nota de vencimiento
  - high     (SLA 2d): new → in_review + nota de vencimiento
  - medium   (SLA 5d): new → in_review + nota de vencimiento
  - Cualquier in_review vencida → añadir nota de escalamiento sin cambiar estado

Diseñado para ejecutarse como cron job diario:
    python manage.py check_overdue_alerts
    python manage.py check_overdue_alerts --dry-run   (solo reporte, sin cambios)
    python manage.py check_overdue_alerts --semester 2024-I
"""

from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from alerts.decisions import RISK_DECISION_MAP
from alerts.models import Alert


class Command(BaseCommand):
    help = 'Detecta alertas vencidas y las escala automáticamente.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Solo reportar alertas vencidas sin aplicar cambios.',
        )
        parser.add_argument(
            '--semester',
            type=str,
            default=None,
            help='Limitar la revisión a un semestre específico (ej: 2024-I).',
        )

    def handle(self, *args, **options):
        dry_run  = options['dry_run']
        semester = options.get('semester')
        now      = timezone.now()

        if dry_run:
            self.stdout.write(self.style.WARNING('\n[DRY RUN] No se aplicarán cambios.\n'))

        self.stdout.write(
            self.style.MIGRATE_HEADING(
                f'\n=== IRA: Verificacion de Vencimientos - {now.date()} ===\n'
            )
        )

        total_overdue   = 0
        total_escalated = 0

        for risk_level, config in sorted(
            RISK_DECISION_MAP.items(), key=lambda x: x[1]['priority']
        ):
            sla_days = config['sla_days']
            cutoff   = now - timedelta(days=sla_days)

            qs = Alert.objects.filter(
                risk_level=risk_level,
                status__in=['new', 'in_review'],
                created_at__lt=cutoff,
            ).select_related('student')

            if semester:
                qs = qs.filter(enrollment_semester=semester)

            count = qs.count()
            if count == 0:
                continue

            total_overdue += count
            label = config['urgency_label'].upper()
            self.stdout.write(
                self.style.ERROR(
                    f'[{label}] {count} alerta(s) vencidas (SLA: {sla_days} día(s))'
                )
            )

            for alert in qs.order_by('created_at'):
                days_overdue = (now - alert.created_at).days
                student_id   = alert.student.student_id
                semester_val = alert.enrollment_semester

                self.stdout.write(
                    f'  * {student_id} | {semester_val} | '
                    f'estado: {alert.status} | '
                    f'vencida hace {days_overdue} dia(s)'
                )

                if dry_run:
                    continue

                # Construir nota de escalamiento
                note = (
                    f'[AUTO {now.date()}] Alerta vencida — '
                    f'{days_overdue} día(s) sin atención (SLA: {sla_days}d). '
                    f'Escalada automáticamente por el sistema IRA.'
                )
                old_notes    = alert.notes or ''
                alert.notes  = (old_notes + '\n' + note).strip()

                # Escalar new → in_review para todos los niveles
                if alert.status == 'new':
                    alert.status      = 'in_review'
                    alert.reviewed_at = now
                    self.stdout.write(
                        self.style.WARNING(f'    -> Escalada a IN_REVIEW automaticamente.')
                    )

                alert.save(update_fields=['notes', 'status', 'reviewed_at'])
                total_escalated += 1

        self.stdout.write('')
        if total_overdue == 0:
            self.stdout.write(self.style.SUCCESS('No hay alertas vencidas. Sistema al día.'))
        else:
            verb = 'detectadas' if dry_run else 'escaladas'
            self.stdout.write(
                self.style.WARNING(
                    f'Total vencidas: {total_overdue} | '
                    f'{"Serían" if dry_run else ""} {verb}: {total_overdue if dry_run else total_escalated}'
                )
            )

        self.stdout.write('')
