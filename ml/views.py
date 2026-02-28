from django.conf import settings
from django.db.models import Count
from django.shortcuts import render
from django.utils import timezone

from alerts.models import Alert, InterventionLog
from ml.models import LayerModel, ModelEvaluation, TrainingRun
from students.models import ImportBatch


def analytics(request):
    now = timezone.now()

    # Modelos activos por capa
    active_models = LayerModel.objects.filter(is_active=True).select_related('layer')

    # Historial de reentrenamientos
    training_runs = TrainingRun.objects.order_by('-started_at')[:10]

    # Evaluaciones recientes champion vs challenger
    evaluations = (
        ModelEvaluation.objects
        .select_related('challenger__layer', 'champion', 'training_run')
        .order_by('-evaluated_at')[:20]
    )

    # Outcomes de intervenciones
    alert_outcomes = (
        InterventionLog.objects
        .values('outcome')
        .annotate(n=Count('id'))
        .order_by('-n')
    )

    # Distribución de alertas por nivel y estado
    alert_by_level = (
        Alert.objects
        .values('risk_level', 'status')
        .annotate(n=Count('id'))
        .order_by('risk_level', 'status')
    )

    # Importaciones desde el último reentrenamiento por importación
    threshold = getattr(settings, 'RETRAIN_AFTER_N_IMPORTS', 0)
    last_import_run = (
        TrainingRun.objects
        .filter(trigger_source='import')
        .order_by('-started_at')
        .first()
    )
    if last_import_run:
        imports_since = ImportBatch.objects.filter(
            status='processed',
            finished_at__gt=last_import_run.started_at,
        ).count()
    else:
        imports_since = ImportBatch.objects.filter(status='processed').count()

    context = {
        'active_models': active_models,
        'training_runs': training_runs,
        'evaluations': evaluations,
        'alert_outcomes': alert_outcomes,
        'alert_by_level': alert_by_level,
        'retrain_threshold': threshold,
        'imports_since_last_retrain': imports_since,
    }
    return render(request, 'ml/analytics.html', context)
