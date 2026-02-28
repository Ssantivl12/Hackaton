from django.db import models
from django.conf import settings
from students.models import Student
from ml.models import StudentRiskProfile


class Alert(models.Model):
    """Alerta generada automáticamente cuando un estudiante supera el umbral de riesgo."""

    RISK_LEVEL_CHOICES = [
        ('low', 'Bajo'),
        ('medium', 'Medio'),
        ('high', 'Alto'),
        ('critical', 'Crítico'),
    ]
    STATUS_CHOICES = [
        ('new', 'Nueva'),
        ('in_review', 'En revisión'),
        ('resolved', 'Resuelta'),
        ('dismissed', 'Descartada'),
    ]

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='alerts')
    risk_profile = models.ForeignKey(StudentRiskProfile, on_delete=models.CASCADE)
    enrollment_semester = models.CharField(max_length=10)
    risk_level = models.CharField(max_length=20, choices=RISK_LEVEL_CHOICES)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='new')

    # Acción sugerida por el motor de decisiones al crear la alerta.
    # Generada automáticamente — guía de primera intervención para el consejero.
    suggested_action = models.TextField(blank=True)

    # Contexto de trigger por capa: {"academic": "both", "engagement": "behavioral"}
    # Permite al motor de reglas afinar las recomendaciones sin releer los scores.
    trigger_context = models.JSONField(default=dict, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name='reviewed_alerts'
    )
    notes = models.TextField(blank=True)

    class Meta:
        verbose_name = 'Alerta'
        verbose_name_plural = 'Alertas'
        ordering = ['-created_at']

    def __str__(self):
        return f"Alerta {self.risk_level.upper()} | {self.student.student_id} | {self.enrollment_semester}"


class InterventionLog(models.Model):
    """Registro de contactos e intervenciones realizadas sobre un estudiante en alerta."""

    OUTCOME_CHOICES = [
        ('commitment', 'Contestó - Con compromiso'),
        ('no_change', 'Contestó - Sin cambio'),
        ('no_answer', 'No contestó'),
        ('not_applicable', 'No aplica'),
    ]

    alert = models.ForeignKey(Alert, on_delete=models.CASCADE, related_name='interventions')
    contacted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, blank=True
    )
    contact_date = models.DateField()
    outcome = models.CharField(max_length=20, choices=OUTCOME_CHOICES)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Registro de Intervención'
        verbose_name_plural = 'Registros de Intervención'
        ordering = ['-contact_date']

    def __str__(self):
        return f"Intervención | {self.alert.student.student_id} | {self.contact_date} | {self.outcome}"
