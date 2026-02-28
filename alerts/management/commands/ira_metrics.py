"""
Management command: ira_metrics

Dashboard de salud del sistema IRA. Muestra en consola:
  - Alertas activas por nivel y estado
  - Alertas vencidas (past SLA)
  - Tasa de intervención (alertas con al menos 1 intervención registrada)
  - Resumen de importaciones recientes (éxito / error)
  - Distribución de riesgo por semestre

Uso:
    python manage.py ira_metrics
    python manage.py ira_metrics --semester 2024-I
"""

from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db.models import Avg, Count, Q
from django.utils import timezone

from alerts.decisions import RISK_DECISION_MAP
from alerts.models import Alert, InterventionLog
from students.models import ImportBatch


class Command(BaseCommand):
    help = 'Muestra el dashboard de salud y métricas del sistema IRA.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--semester',
            type=str,
            default=None,
            help='Filtrar métricas por semestre (ej: 2024-I). Si se omite, muestra todos.',
        )

    def handle(self, *args, **options):
        semester = options.get('semester')
        now      = timezone.now()

        self.stdout.write(self.style.MIGRATE_HEADING('\n' + '=' * 50))
        self.stdout.write(self.style.MIGRATE_HEADING('Sistema IRA - Dashboard de Metricas'))
        self.stdout.write(self.style.MIGRATE_HEADING(now.strftime('%Y-%m-%d %H:%M')))
        self.stdout.write(self.style.MIGRATE_HEADING('=' * 50 + '\n'))

        alert_qs = Alert.objects.all()
        if semester:
            alert_qs = alert_qs.filter(enrollment_semester=semester)
            self.stdout.write(f'Filtro: semestre = {semester}\n')

        # ── 1. Alertas por nivel y estado ─────────────────────────────────
        self._section('1. Alertas por Nivel y Estado')
        totals = alert_qs.values('risk_level', 'status').annotate(n=Count('id'))
        by_level: dict[str, dict[str, int]] = {}
        for row in totals:
            by_level.setdefault(row['risk_level'], {})[row['status']] = row['n']

        level_labels = {'critical': 'CRÍTICO', 'high': 'ALTO', 'medium': 'MEDIO', 'low': 'BAJO'}
        for level in ['critical', 'high', 'medium', 'low']:
            counts = by_level.get(level, {})
            if not counts:
                continue
            total_level = sum(counts.values())
            detail = ' | '.join(f'{s}: {n}' for s, n in sorted(counts.items()))
            self.stdout.write(
                f'  {level_labels.get(level, level):10s}  total={total_level:4d}   [{detail}]'
            )

        total_alerts = alert_qs.count()
        self.stdout.write(f'\n  Total alertas: {total_alerts}')

        # ── 2. Alertas vencidas (past SLA) ────────────────────────────────
        self._section('2. Alertas Vencidas (past SLA)')
        overdue_total = 0
        for risk_level, config in sorted(RISK_DECISION_MAP.items(), key=lambda x: x[1]['priority']):
            sla_days = config['sla_days']
            cutoff   = now - timedelta(days=sla_days)
            qs       = alert_qs.filter(
                risk_level=risk_level,
                status__in=['new', 'in_review'],
                created_at__lt=cutoff,
            )
            count = qs.count()
            if count:
                overdue_total += count
                label = config['urgency_label']
                self.stdout.write(
                    self.style.ERROR(
                        f'  {label:10s} ({risk_level}) — {count} vencida(s) (SLA {sla_days}d)'
                    )
                )

        if overdue_total == 0:
            self.stdout.write(self.style.SUCCESS('  Sin alertas vencidas. OK'))
        else:
            self.stdout.write(
                self.style.WARNING(
                    f'\n  Ejecutar: python manage.py check_overdue_alerts'
                )
            )

        # ── 3. Tasa de intervención ────────────────────────────────────────
        self._section('3. Tasa de Intervención')
        active_alerts = alert_qs.filter(status__in=['new', 'in_review']).count()
        intervened = (
            alert_qs
            .filter(status__in=['new', 'in_review'])
            .annotate(n_interventions=Count('interventions'))
            .filter(n_interventions__gt=0)
            .count()
        )
        if active_alerts > 0:
            rate = intervened / active_alerts * 100
            self.stdout.write(f'  Activas: {active_alerts} | Con intervención: {intervened} ({rate:.1f}%)')
            pending_no_contact = active_alerts - intervened
            if pending_no_contact:
                self.stdout.write(
                    self.style.WARNING(f'  Sin primer contacto aún: {pending_no_contact}')
                )
        else:
            self.stdout.write('  Sin alertas activas.')

        # ── 4. Resultados de intervenciones ───────────────────────────────
        self._section('4. Resultados de Intervenciones')
        outcome_counts = (
            InterventionLog.objects.filter(alert__in=alert_qs)
            .values('outcome')
            .annotate(n=Count('id'))
            .order_by('-n')
        )
        outcome_labels = {
            'commitment':   'Con compromiso',
            'no_change':    'Sin cambio',
            'no_answer':    'Sin respuesta',
            'not_applicable': 'No aplica',
        }
        total_interventions = sum(r['n'] for r in outcome_counts)
        if total_interventions:
            self.stdout.write(f'  Total intervenciones: {total_interventions}')
            for row in outcome_counts:
                pct = row['n'] / total_interventions * 100
                label = outcome_labels.get(row['outcome'], row['outcome'])
                self.stdout.write(f'  {label:25s}: {row["n"]:4d} ({pct:.1f}%)')
        else:
            self.stdout.write('  Sin intervenciones registradas.')

        # ── 5. Importaciones recientes ────────────────────────────────────
        self._section('5. Importaciones Recientes (ultimas 10)')
        batches = list(ImportBatch.objects.order_by('-created_at')[:10])
        if not batches:
            self.stdout.write('  Sin importaciones registradas.')
        else:
            ok = failed = 0
            for b in batches:
                status_style = self.style.SUCCESS if b.status == 'processed' else self.style.ERROR
                self.stdout.write(
                    status_style(
                        f'  [{b.status:10s}] {b.source_filename[:40]:40s} '
                        f'rows={b.total_rows:4d} ok={b.processed_rows:4d} fail={b.failed_rows}'
                    )
                )
                if b.status == 'processed':
                    ok += 1
                else:
                    failed += 1
            self.stdout.write(f'\n  Procesadas: {ok} | Con errores: {failed}')

        self.stdout.write('\n' + '-' * 50 + '\n')

    def _section(self, title: str) -> None:
        self.stdout.write(self.style.MIGRATE_HEADING(f'\n-- {title}'))
