from django.db import models
from students.models import Student


class AcademicRecord(models.Model):

    TREND_CHOICES = [
        ('ascending', 'Ascendente'),
        ('stable', 'Estable'),
        ('descending', 'Descendente'),
        ('critical', 'Crítico'),
    ]

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='academic_records')
    enrollment_semester = models.CharField(max_length=10)  # e.g. "2024-I"

    # --- Capa Académica (features ML) ---
    current_semester = models.IntegerField()                     # peso: Alto
    current_avg_grade = models.FloatField()                      # peso: Crítico  (0-100)
    semester_avg_grade = models.FloatField()                     # peso: Alto     (0-100)
    failed_courses_current = models.IntegerField(default=0)      # peso: Crítico
    failed_courses_accumulated = models.IntegerField(default=0)  # peso: Alto
    repeated_semester = models.BooleanField(default=False)       # peso: Crítico
    credits_enrolled = models.IntegerField()                     # peso: Medio
    credits_passed = models.IntegerField()                       # peso: Medio
    expected_credits = models.IntegerField()                     # peso: Medio
    academic_performance_trend = models.CharField(              # peso: Alto
        max_length=20, choices=TREND_CHOICES, null=True, blank=True
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Registro Académico'
        verbose_name_plural = 'Registros Académicos'
        unique_together = ('student', 'enrollment_semester')

    def __str__(self):
        return f"{self.student.student_id} | {self.enrollment_semester} | avg: {self.current_avg_grade}"

    @property
    def credit_progress_ratio(self):
        """Ratio de avance real vs esperado."""
        if self.expected_credits == 0:
            return 0
        return self.credits_passed / self.expected_credits
