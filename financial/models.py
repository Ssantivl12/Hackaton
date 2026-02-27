from django.db import models
from students.models import Student


class FinancialRecord(models.Model):

    PAYMENT_STATUS_CHOICES = [
        ('current', 'Al día'),
        ('overdue_1', '1 mes de atraso'),
        ('overdue_2plus', '2+ meses de atraso'),
        ('agreement', 'Convenio de pago'),
    ]
    INCOME_BRACKET_CHOICES = [
        ('low', '< 3,000 Bs'),
        ('medium_low', '3,000 – 6,000 Bs'),
        ('medium_high', '6,000 – 10,000 Bs'),
        ('high', '> 10,000 Bs'),
    ]
    HOUSING_TYPE_CHOICES = [
        ('family_home', 'Casa familiar'),
        ('rental', 'Alquiler'),
        ('pension', 'Pensión'),
        ('other', 'Otro'),
    ]

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='financial_records')
    enrollment_semester = models.CharField(max_length=10)

    # --- Capa Financiero / Socioeconómico (features ML) ---
    tuition_payment_status = models.CharField(              # peso: Crítico
        max_length=20, choices=PAYMENT_STATUS_CHOICES
    )
    months_overdue = models.IntegerField(default=0)         # peso: Crítico
    has_scholarship = models.BooleanField(default=False)    # peso: Alto
    scholarship_percentage = models.FloatField(default=0)   # peso: Alto     (0-100)
    scholarship_at_risk = models.BooleanField(default=False)# peso: Crítico
    payment_plan_active = models.BooleanField(default=False)# peso: Medio
    family_income_bracket = models.CharField(               # peso: Alto
        max_length=20, choices=INCOME_BRACKET_CHOICES, null=True, blank=True
    )
    works_while_studying = models.BooleanField(default=False)   # peso: Alto
    work_hours_per_week = models.IntegerField(default=0)        # peso: Medio
    receives_family_support = models.BooleanField(default=True) # peso: Alto
    distance_to_campus_km = models.FloatField(null=True, blank=True)  # peso: Medio
    has_vehicle = models.BooleanField(default=False)            # peso: Bajo
    housing_type = models.CharField(                            # peso: Medio
        max_length=20, choices=HOUSING_TYPE_CHOICES, null=True, blank=True
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Registro Financiero'
        verbose_name_plural = 'Registros Financieros'
        unique_together = ('student', 'enrollment_semester')

    def __str__(self):
        return f"{self.student.student_id} | {self.enrollment_semester} | pago: {self.tuition_payment_status}"
