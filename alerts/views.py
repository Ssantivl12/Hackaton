from django.contrib import messages
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from academic.models import AcademicRecord
from alerts.forms import InterventionLogForm
from alerts.models import Alert, InterventionLog
from alerts.service import (
    dismiss_alert,
    get_full_decision_context,
    mark_in_review,
    process_intervention_outcome,
    resolve_alert,
)
from alerts.decisions import get_decision_for_alert
from attendance.models import AttendanceRecord
from ml.models import StudentLayerScore


def alert_list(request):
    qs = Alert.objects.select_related('student', 'risk_profile')

    semester = request.GET.get('semester', '').strip()
    level    = request.GET.get('level', '').strip()
    status   = request.GET.get('status', '').strip()

    if semester:
        qs = qs.filter(enrollment_semester=semester)
    if level:
        qs = qs.filter(risk_level=level)
    if status:
        qs = qs.filter(status=status)

    now = timezone.now()
    context = {
        'alerts': qs.order_by('-risk_profile__total_risk_score', 'created_at'),
        'semesters': (
            Alert.objects
            .values_list('enrollment_semester', flat=True)
            .distinct()
            .order_by('-enrollment_semester')
        ),
        'counts': {
            'new': Alert.objects.filter(status='new').count(),
            'in_review': Alert.objects.filter(status='in_review').count(),
            'resolved_month': Alert.objects.filter(
                status='resolved',
                reviewed_at__month=now.month,
                reviewed_at__year=now.year,
            ).count(),
        },
        'filters': {'semester': semester, 'level': level, 'status': status},
    }
    return render(request, 'alerts/alert_list.html', context)


def alert_detail(request, pk):
    alert = get_object_or_404(
        Alert.objects.select_related('student', 'risk_profile', 'reviewed_by'),
        pk=pk,
    )
    context = {
        'alert': alert,
        'layer_scores': StudentLayerScore.objects.filter(
            student=alert.student,
            enrollment_semester=alert.enrollment_semester,
        ).select_related('layer'),
        'decision': get_decision_for_alert(alert),
        'full_context': get_full_decision_context(alert),
        'interventions': alert.interventions.order_by('-contact_date'),
        'intervention_form': InterventionLogForm(),
        'acad': AcademicRecord.objects.filter(
            student=alert.student,
            enrollment_semester=alert.enrollment_semester,
        ).first(),
        'att': AttendanceRecord.objects.filter(
            student=alert.student,
            enrollment_semester=alert.enrollment_semester,
        ).first(),
    }
    return render(request, 'alerts/alert_detail.html', context)


def alert_action(request, pk):
    if request.method != 'POST':
        return redirect('alerts:alert_detail', pk=pk)

    alert = get_object_or_404(Alert, pk=pk)
    action = request.POST.get('action', '')
    notes = request.POST.get('notes', '')
    user = request.user if request.user.is_authenticated else None

    try:
        if action == 'mark_in_review':
            transitioned = mark_in_review(alert, user)
            if transitioned:
                messages.success(request, 'Alerta tomada en revisión.')
            else:
                messages.warning(request, 'La alerta ya no está en estado "Nueva".')
        elif action == 'resolve':
            resolve_alert(alert, user, notes)
            messages.success(request, 'Alerta resuelta correctamente.')
        elif action == 'dismiss':
            dismiss_alert(alert, user, notes)
            messages.success(request, 'Alerta descartada.')
        else:
            messages.error(request, f'Acción desconocida: {action}')
    except Exception as exc:
        messages.error(request, f'Error al ejecutar acción: {exc}')

    return redirect('alerts:alert_detail', pk=pk)


def intervene(request, pk):
    if request.method != 'POST':
        return redirect('alerts:alert_detail', pk=pk)

    alert = get_object_or_404(Alert, pk=pk)
    form = InterventionLogForm(request.POST)
    user = request.user if request.user.is_authenticated else None

    if form.is_valid():
        try:
            log = InterventionLog.objects.create(
                alert=alert,
                contacted_by=user,
                **form.cleaned_data,
            )
            process_intervention_outcome(alert, log)
        except Exception as exc:
            messages.error(request, f'No se pudo registrar la intervención: {exc}')
            return redirect('alerts:alert_detail', pk=pk)
        messages.success(request, 'Intervención registrada correctamente.')
    else:
        messages.error(request, f'Error en el formulario: {form.errors.as_text()}')

    return redirect('alerts:alert_detail', pk=pk)
