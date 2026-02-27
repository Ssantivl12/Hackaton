from django.db import models
from students.models import Student


class AttendanceRecord(models.Model):

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='attendance_records')
    enrollment_semester = models.CharField(max_length=10)

    # --- Capa Asistencia (features ML) ---
    attendance_rate_current = models.FloatField()           # peso: Crítico  (0-100)
    attendance_rate_previous = models.FloatField(           # peso: Alto     (0-100)
        null=True, blank=True
    )
    absences_last_30_days = models.IntegerField(default=0)  # peso: Crítico
    consecutive_absences_max = models.IntegerField(         # peso: Alto
        default=0
    )
    late_arrivals_count = models.IntegerField(default=0)    # peso: Medio
    platform_login_frequency = models.IntegerField(         # peso: Alto  (últimos 30 días)
        default=0
    )
    assignment_submission_rate = models.FloatField(         # peso: Alto  (0-100)
        null=True, blank=True
    )
    days_since_last_attendance = models.IntegerField(       # peso: Crítico
        default=0
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Registro de Asistencia'
        verbose_name_plural = 'Registros de Asistencia'
        unique_together = ('student', 'enrollment_semester')

    def __str__(self):
        return f"{self.student.student_id} | {self.enrollment_semester} | asistencia: {self.attendance_rate_current}%"
