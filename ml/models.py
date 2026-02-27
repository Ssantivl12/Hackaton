from django.db import models
from students.models import Student


class AnomalyLayer(models.Model):
    """Configuración de cada capa de detección (Académico, Asistencia, Financiero, Inscripción)."""

    name = models.CharField(max_length=50, unique=True)
    display_name = models.CharField(max_length=100)
    weight = models.FloatField(help_text="Peso de esta capa en el score global (0-1). La suma de todas debe ser 1.")
    features = models.JSONField(help_text="Lista de nombres de features usadas en esta capa")
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Capa de Anomalía'
        verbose_name_plural = 'Capas de Anomalía'

    def __str__(self):
        return f"{self.display_name} (peso: {self.weight})"


class LayerModel(models.Model):
    """Versión entrenada de un modelo para una capa específica."""

    layer = models.ForeignKey(AnomalyLayer, on_delete=models.CASCADE, related_name='models')
    version = models.IntegerField(default=1)

    # Rutas a los artefactos serializados (.pkl)
    scaler_path = models.CharField(max_length=255)
    kmeans_path = models.CharField(max_length=255)
    iforest_path = models.CharField(max_length=255)

    # Métricas de entrenamiento
    n_clusters = models.IntegerField()
    silhouette_score = models.FloatField(null=True, blank=True)
    auc_roc = models.FloatField(null=True, blank=True)
    contamination = models.FloatField(default=0.05)

    n_samples = models.IntegerField()
    trained_on = models.DateTimeField()
    is_active = models.BooleanField(default=False)

    class Meta:
        verbose_name = 'Modelo de Capa'
        verbose_name_plural = 'Modelos de Capa'
        unique_together = ('layer', 'version')

    def __str__(self):
        return f"{self.layer.name} v{self.version} | silhouette: {self.silhouette_score}"


class ClusterProfile(models.Model):
    """Perfil de riesgo de cada clúster generado por K-Means."""

    RISK_LABEL_CHOICES = [
        ('low', 'Bajo'),
        ('medium', 'Medio'),
        ('high', 'Alto'),
        ('critical', 'Crítico'),
    ]
    RISK_SCORE_MAP = {'low': 0.10, 'medium': 0.40, 'high': 0.70, 'critical': 1.00}

    layer_model = models.ForeignKey(LayerModel, on_delete=models.CASCADE, related_name='clusters')
    cluster_id = models.IntegerField()
    centroid_values = models.JSONField(help_text="Valores del centroide por feature")
    risk_label = models.CharField(max_length=20, choices=RISK_LABEL_CHOICES)
    cluster_risk_score = models.FloatField(help_text="Score numérico derivado del risk_label (0.1 / 0.4 / 0.7 / 1.0)")
    auto_labeled = models.BooleanField(default=True, help_text="True si fue etiquetado automáticamente por centroide")
    student_count = models.IntegerField(default=0)

    class Meta:
        verbose_name = 'Perfil de Clúster'
        verbose_name_plural = 'Perfiles de Clúster'
        unique_together = ('layer_model', 'cluster_id')

    def __str__(self):
        return f"Clúster {self.cluster_id} | {self.layer_model.layer.name} | riesgo: {self.risk_label}"

    def save(self, *args, **kwargs):
        self.cluster_risk_score = self.RISK_SCORE_MAP.get(self.risk_label, 0.10)
        super().save(*args, **kwargs)


class StudentLayerScore(models.Model):
    """Score de un estudiante en una capa específica para un semestre dado."""

    TRIGGER_TYPE_CHOICES = [
        ('structural', 'Riesgo estructural'),
        ('behavioral', 'Cambio de comportamiento'),
        ('both', 'Ambos'),
        ('none', 'Sin riesgo'),
    ]

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='layer_scores')
    layer = models.ForeignKey(AnomalyLayer, on_delete=models.CASCADE)
    cluster_profile = models.ForeignKey(ClusterProfile, on_delete=models.SET_NULL, null=True)
    enrollment_semester = models.CharField(max_length=10)

    # Pista A — Riesgo estructural (del clúster)
    cluster_risk_score = models.FloatField()

    # Pista B — Anomalía de comportamiento (Isolation Forest)
    anomaly_score = models.FloatField(help_text="Normalizado [0,1]. 1 = muy anómalo.")

    # Score combinado final
    final_layer_score = models.FloatField()
    trigger_type = models.CharField(max_length=20, choices=TRIGGER_TYPE_CHOICES, default='none')

    computed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Score por Capa'
        verbose_name_plural = 'Scores por Capa'
        unique_together = ('student', 'layer', 'enrollment_semester')

    def __str__(self):
        return f"{self.student.student_id} | {self.layer.name} | {self.enrollment_semester} | {self.final_layer_score:.2f}"


class StudentRiskProfile(models.Model):
    """Perfil de riesgo consolidado del estudiante por semestre."""

    RISK_LEVEL_CHOICES = [
        ('low', 'Bajo'),
        ('medium', 'Medio'),
        ('high', 'Alto'),
        ('critical', 'Crítico'),
    ]

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='risk_profiles')
    enrollment_semester = models.CharField(max_length=10)
    total_risk_score = models.FloatField()
    risk_level = models.CharField(max_length=20, choices=RISK_LEVEL_CHOICES)
    triggered_layers = models.ManyToManyField(AnomalyLayer, blank=True)
    computed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Perfil de Riesgo'
        verbose_name_plural = 'Perfiles de Riesgo'
        unique_together = ('student', 'enrollment_semester')
        ordering = ['-computed_at']

    def __str__(self):
        return f"{self.student.student_id} | {self.enrollment_semester} | {self.risk_level} ({self.total_risk_score:.2f})"
