"""
Management command: python manage.py score_students

Opciones:
  --semester <2024-I>   Semestre a procesar (obligatorio)
  --student <id>        Puntuar solo un estudiante específico
  --verbose             Mostrar detalle por capa
"""

from django.core.management.base import BaseCommand, CommandError

from ml.scoring.pipeline import score_all_students, score_student


class Command(BaseCommand):
    help = 'Calcula el perfil de riesgo IRA para estudiantes de un semestre'

    def add_arguments(self, parser):
        parser.add_argument(
            '--semester',
            type=str,
            required=True,
            help='Semestre a procesar (ej: 2024-I)',
        )
        parser.add_argument(
            '--student',
            type=str,
            help='student_id para puntuar solo un estudiante',
        )
        parser.add_argument(
            '--verbose',
            action='store_true',
            help='Mostrar detalle por capa durante el scoring',
        )

    def handle(self, *args, **options):
        semester = options['semester']

        self.stdout.write(self.style.MIGRATE_HEADING(
            f'\nIniciando scoring IRA — Semestre: {semester}\n'
        ))

        try:
            if options['student']:
                from students.models import Student
                try:
                    student = Student.objects.get(student_id=options['student'])
                except Student.DoesNotExist:
                    raise CommandError(f"Estudiante '{options['student']}' no encontrado.")

                result = score_student(student, semester, verbose=True)

                if result['status'] == 'no_data':
                    self.stdout.write(self.style.WARNING('Sin datos para este semestre.'))
                elif result['status'] == 'no_models':
                    self.stdout.write(self.style.WARNING('Sin modelos entrenados activos.'))
                else:
                    level = result['risk_level'].upper()
                    score = result['risk_score']
                    style = {
                        'LOW':      self.style.SUCCESS,
                        'MEDIUM':   self.style.WARNING,
                        'HIGH':     self.style.ERROR,
                        'CRITICAL': self.style.ERROR,
                    }.get(level, self.style.NOTICE)
                    self.stdout.write(style(f'\nRiesgo: {level} (score: {score:.4f})'))
                    if result['alert']:
                        self.stdout.write(f'Alerta generada: {result["alert"]}')

            else:
                summary = score_all_students(semester, verbose=options['verbose'])
                self._print_summary(summary)

        except Exception as exc:
            raise CommandError(f'Error durante el scoring: {exc}') from exc

        self.stdout.write(self.style.SUCCESS('\nScoring completado.\n'))

    def _print_summary(self, summary: dict):
        total = sum(summary.values())
        self.stdout.write(self.style.MIGRATE_HEADING('\n  Resumen de riesgo:'))
        self.stdout.write(f"  {'Nivel':<12} {'Estudiantes':>12}  {'%':>6}")
        self.stdout.write('  ' + '─' * 34)
        for level in ('critical', 'high', 'medium', 'low', 'no_data'):
            count = summary.get(level, 0)
            pct = (count / total * 100) if total > 0 else 0
            self.stdout.write(f"  {level.upper():<12} {count:>12}  {pct:>5.1f}%")
        self.stdout.write(f"  {'TOTAL':<12} {total:>12}")
        self.stdout.write('')
