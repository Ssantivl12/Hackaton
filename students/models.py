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


class ImportBatch(models.Model):
    """Metadata and execution state for a teacher upload batch."""

    STATUS_CHOICES = [
        ('uploaded', 'Subido'),
        ('validated', 'Validado'),
        ('processed', 'Procesado'),
        ('failed', 'Fallido'),
    ]

    template_version = models.CharField(max_length=20, default='v1')
    source_filename = models.CharField(max_length=255)
    source_path = models.CharField(max_length=500, blank=True)

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='uploaded')

    total_rows = models.PositiveIntegerField(default=0)
    valid_rows = models.PositiveIntegerField(default=0)
    processed_rows = models.PositiveIntegerField(default=0)
    failed_rows = models.PositiveIntegerField(default=0)

    missing_required_columns = models.JSONField(default=list, blank=True)
    unknown_columns = models.JSONField(default=list, blank=True)
    file_errors = models.JSONField(default=list, blank=True)
    summary = models.JSONField(default=dict, blank=True)

    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Lote de Importacion'
        verbose_name_plural = 'Lotes de Importacion'
        ordering = ['-created_at']

    def __str__(self):
        return f"Batch #{self.id} | {self.source_filename} | {self.status}"


class ImportRowError(models.Model):
    """Validation or processing error attached to an import batch row."""

    batch = models.ForeignKey(ImportBatch, on_delete=models.CASCADE, related_name='row_errors')
    row_number = models.PositiveIntegerField()
    column_name = models.CharField(max_length=100)
    raw_value = models.TextField(blank=True)
    message = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Error de Fila Importada'
        verbose_name_plural = 'Errores de Filas Importadas'
        ordering = ['row_number', 'id']

    def __str__(self):
        return f"Batch #{self.batch_id} | row {self.row_number} | {self.column_name}"


class ImportRowResult(models.Model):
    """Per-row processing outcome for traceability and auditing."""

    STATUS_CHOICES = [
        ('processed', 'Procesada'),
        ('failed', 'Fallida'),
    ]

    batch = models.ForeignKey(ImportBatch, on_delete=models.CASCADE, related_name='row_results')
    row_number = models.PositiveIntegerField()
    student = models.ForeignKey(
        Student,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='import_row_results',
    )
    student_id_value = models.CharField(max_length=20, blank=True)
    enrollment_semester = models.CharField(max_length=10, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES)
    message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Resultado de Fila Importada'
        verbose_name_plural = 'Resultados de Filas Importadas'
        ordering = ['row_number', 'id']

    def __str__(self):
        return f"Batch #{self.batch_id} | row {self.row_number} | {self.status}"
