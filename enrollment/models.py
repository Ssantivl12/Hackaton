from django.db import models
from students.models import Student


class EnrollmentRecord(models.Model):

    MODALITY_CHOICES = [
        ('presential', 'Presencial'),
        ('online', 'Online'),
        ('hybrid', 'Híbrida'),
    ]

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='enrollment_records')
    enrollment_semester = models.CharField(max_length=10)

    # --- Capa Inscripción (features ML) ---
    enrollment_date = models.DateField()                        # peso: Medio
    days_to_enrollment = models.IntegerField()                  # peso: Alto
    enrollment_changes_count = models.IntegerField(default=0)   # peso: Alto
    career_change_history = models.IntegerField(default=0)      # peso: Alto
    previous_dropout_attempt = models.BooleanField(default=False)   # peso: Crítico
    semesters_since_last_enrollment = models.IntegerField(default=0) # peso: Alto
    enrollment_modality = models.CharField(                     # peso: Medio
        max_length=20, choices=MODALITY_CHOICES, default='presential'
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Registro de Inscripción'
        verbose_name_plural = 'Registros de Inscripción'
        unique_together = ('student', 'enrollment_semester')

    def __str__(self):
        return f"{self.student.student_id} | {self.enrollment_semester} | días: {self.days_to_enrollment}"
