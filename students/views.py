import json
import os
import tempfile
from pathlib import Path

from django.contrib import messages
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from academic.models import AcademicRecord
from alerts.models import Alert
from attendance.models import AttendanceRecord
from ml.models import AnomalyLayer, StudentLayerScore, StudentRiskProfile
from students.forms import ImportUploadForm
from students.importing.service import TeacherExcelImportService
from students.models import ImportBatch, ImportRowError, ImportRowResult, Student


def dashboard(request):
    now = timezone.now()

    # KPIs de alertas activas
    active_risk = dict(
        Alert.objects.filter(status__in=['new', 'in_review'])
        .values('risk_level')
        .annotate(n=Count('id'))
        .values_list('risk_level', 'n')
    )

    # Distribución total para Chart.js
    all_risk = {'low': 0, 'medium': 0, 'high': 0, 'critical': 0}
    for row in Alert.objects.values('risk_level').annotate(n=Count('id')):
        all_risk[row['risk_level']] = row['n']

    # Alertas por capa para Chart.js
    layer_counts = []
    for layer in AnomalyLayer.objects.all():
        n = Alert.objects.filter(risk_profile__triggered_layers=layer).count()
        layer_counts.append({'layer': layer.display_name, 'n': n})

    context = {
        'total_students': Student.objects.count(),
        'critical_alerts': active_risk.get('critical', 0),
        'high_alerts': active_risk.get('high', 0),
        'new_unattended': Alert.objects.filter(status='new').count(),
        'resolved_month': Alert.objects.filter(
            status='resolved',
            reviewed_at__month=now.month,
            reviewed_at__year=now.year,
        ).count(),
        'top_alerts': Alert.objects.filter(status__in=['new', 'in_review'])
            .select_related('student', 'risk_profile')
            .order_by('-risk_profile__total_risk_score')[:15],
        'recent_batches': ImportBatch.objects.order_by('-created_at')[:5],
        'risk_counts_json': json.dumps(all_risk),
        'layer_counts_json': json.dumps(layer_counts),
    }
    return render(request, 'students/dashboard.html', context)


def student_detail(request, sid):
    student = get_object_or_404(Student, student_id=sid)
    context = {
        'student': student,
        'risk_profiles': StudentRiskProfile.objects.filter(student=student)
            .prefetch_related('triggered_layers')
            .order_by('-enrollment_semester'),
        'alerts': Alert.objects.filter(student=student).order_by('-created_at')[:10],
        'academic_records': AcademicRecord.objects.filter(student=student).order_by('-enrollment_semester'),
        'attendance_records': AttendanceRecord.objects.filter(student=student).order_by('-enrollment_semester'),
        'layer_scores': StudentLayerScore.objects.filter(student=student)
            .select_related('layer')
            .order_by('-enrollment_semester'),
    }
    return render(request, 'students/student_detail.html', context)


def import_list(request):
    if request.method == 'POST':
        form = ImportUploadForm(request.POST, request.FILES)
        if form.is_valid():
            f = request.FILES['file']
            sheet_raw = (form.cleaned_data.get('sheet') or '0').strip()
            sheet = int(sheet_raw) if sheet_raw.isdigit() else sheet_raw

            suffix = Path(f.name).suffix or '.xlsx'
            with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
                for chunk in f.chunks():
                    tmp.write(chunk)
                tmp_path = Path(tmp.name)

            try:
                batch = TeacherExcelImportService().run(file_path=tmp_path, sheet_name=sheet)
            finally:
                os.unlink(tmp_path)

            if batch.status == 'processed':
                messages.success(
                    request,
                    f'Importación completada: {batch.processed_rows} filas procesadas, '
                    f'{batch.failed_rows} errores.',
                )
            else:
                messages.error(
                    request,
                    f'Importación con errores: {batch.failed_rows} filas fallidas. '
                    f'Revisa el detalle del batch.',
                )
            return redirect('students:import_detail', pk=batch.pk)
        # form inválido — cae al render de abajo con el form con errores
    else:
        form = ImportUploadForm()

    context = {
        'batches': ImportBatch.objects.order_by('-created_at')[:50],
        'form': form,
    }
    return render(request, 'students/import_list.html', context)


def import_detail(request, pk):
    batch = get_object_or_404(ImportBatch, pk=pk)
    context = {
        'batch': batch,
        'row_errors': ImportRowError.objects.filter(batch=batch).order_by('row_number')[:100],
        'row_results': ImportRowResult.objects.filter(batch=batch).order_by('row_number')[:100],
        'scoring_summary': (batch.summary or {}).get('scoring', {}),
    }
    return render(request, 'students/import_detail.html', context)
