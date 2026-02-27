from django.db import models


class Student(models.Model):

    GENDER_CHOICES = [('M', 'Masculino'), ('F', 'Femenino'), ('O', 'Otro')]
    CIVIL_STATUS_CHOICES = [
        ('single', 'Soltero/a'),
        ('married', 'Casado/a'),
        ('union', 'Unión libre'),
        ('divorced', 'Divorciado/a'),
        ('widowed', 'Viudo/a'),
    ]
    HIGH_SCHOOL_TYPE_CHOICES = [
        ('private', 'Privado'),
        ('public', 'Público'),
        ('convenio', 'Convenio'),
    ]

    # --- Identificación ---
    student_id = models.CharField(max_length=20, unique=True)
    career_code = models.CharField(max_length=20)
    entry_year = models.IntegerField()

    # --- Datos personales ---
    age = models.IntegerField(null=True, blank=True)
    gender = models.CharField(max_length=1, choices=GENDER_CHOICES, null=True, blank=True)
    civil_status = models.CharField(max_length=20, choices=CIVIL_STATUS_CHOICES, null=True, blank=True)
    has_dependents = models.BooleanField(default=False)

    # --- Contacto ---
    contact_phone = models.CharField(max_length=20, blank=True)
    contact_email = models.EmailField(blank=True)
    emergency_contact_name = models.CharField(max_length=100, blank=True)
    emergency_contact_phone = models.CharField(max_length=20, blank=True)
    family_contact_responsive = models.BooleanField(null=True, blank=True)

    # --- Procedencia académica ---
    high_school_origin = models.CharField(max_length=150, blank=True)
    high_school_type = models.CharField(max_length=20, choices=HIGH_SCHOOL_TYPE_CHOICES, null=True, blank=True)
    admission_exam_score = models.FloatField(null=True, blank=True)

    # --- Contexto universitario ---
    academic_advisor = models.CharField(max_length=100, blank=True)
    psychological_support_used = models.BooleanField(default=False)
    extracurricular_participation = models.IntegerField(default=0)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Estudiante'
        verbose_name_plural = 'Estudiantes'

    def __str__(self):
        return f"{self.student_id} — {self.career_code}"
