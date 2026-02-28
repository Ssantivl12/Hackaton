"""
Tests del sistema de alertas IRA.

Cubre:
  - Motor de decisiones (decisions.py)
  - Comando check_overdue_alerts
  - Preservación del estado de alerta en rescore
"""

from datetime import timedelta
from io import StringIO

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from alerts.decisions import (
    _dominant_trigger,
    build_suggested_action,
    get_next_action_for_outcome,
    get_priority_order,
    should_escalate,
)
from alerts.models import Alert
from ml.models import AnomalyLayer, LayerModel, StudentRiskProfile
from students.models import Student


# ---------------------------------------------------------------------------
# Helpers de fixtures
# ---------------------------------------------------------------------------

def make_student(student_id='STU001'):
    return Student.objects.create(
        student_id=student_id,
        career_code='ING',
        entry_year=2022,
    )


def make_layer(name='academic'):
    return AnomalyLayer.objects.create(
        name=name,
        display_name=name.title(),
        weight=0.35,
        features=['gpa', 'failed_units'],
        is_active=True,
    )


def make_layer_model(layer, version=1, silhouette=0.55, is_active=True):
    return LayerModel.objects.create(
        layer=layer,
        version=version,
        scaler_path='/tmp/scaler.pkl',
        kmeans_path='/tmp/kmeans.pkl',
        iforest_path='/tmp/iforest.pkl',
        n_clusters=3,
        silhouette_score=silhouette,
        contamination=0.05,
        n_samples=500,
        trained_on=timezone.now(),
        is_active=is_active,
    )


def make_risk_profile(student, risk_level='high', semester='2024-I'):
    return StudentRiskProfile.objects.create(
        student=student,
        enrollment_semester=semester,
        total_risk_score=0.65,
        risk_level=risk_level,
    )


def make_alert(student, risk_profile, risk_level='high', status='new', semester='2024-I'):
    return Alert.objects.create(
        student=student,
        risk_profile=risk_profile,
        enrollment_semester=semester,
        risk_level=risk_level,
        status=status,
    )


# ---------------------------------------------------------------------------
# 1. Motor de decisiones
# ---------------------------------------------------------------------------

class TestDominantTrigger(TestCase):

    def test_both_wins_when_explicit(self):
        ctx = {'academic': 'both', 'engagement': 'structural'}
        self.assertEqual(_dominant_trigger(ctx), 'both')

    def test_both_wins_when_structural_and_behavioral_coexist(self):
        ctx = {'academic': 'structural', 'engagement': 'behavioral'}
        self.assertEqual(_dominant_trigger(ctx), 'both')

    def test_structural_only(self):
        ctx = {'academic': 'structural', 'enrollment': 'structural'}
        self.assertEqual(_dominant_trigger(ctx), 'structural')

    def test_behavioral_only(self):
        ctx = {'engagement': 'behavioral'}
        self.assertEqual(_dominant_trigger(ctx), 'behavioral')

    def test_empty_context_returns_none(self):
        self.assertIsNone(_dominant_trigger({}))

    def test_all_none_returns_none(self):
        ctx = {'academic': 'none', 'engagement': 'none'}
        self.assertIsNone(_dominant_trigger(ctx))


class TestBuildSuggestedAction(TestCase):

    def test_includes_initial_action_for_critical(self):
        action = build_suggested_action('critical', {}, [])
        self.assertIn('Protocolo de emergencia', action)

    def test_includes_both_trigger_extra(self):
        action = build_suggested_action('high', {'academic': 'both'}, ['academic'])
        self.assertIn('ALERTA COMBINADA', action)

    def test_includes_layer_actions_for_academic(self):
        action = build_suggested_action('medium', {}, ['academic'])
        # LAYER_ACTION_MAP['academic'] incluye "notas" en su primer item
        self.assertIn('notas', action.lower())

    def test_bullet_format(self):
        action = build_suggested_action('medium', {}, [])
        self.assertTrue(action.startswith('•'))

    def test_structural_trigger_mentions_structural(self):
        action = build_suggested_action('medium', {'academic': 'structural'}, [])
        self.assertIn('estructural', action.lower())


class TestShouldEscalate(TestCase):

    def _alert(self, risk_level):
        student = make_student(f'ESC_{risk_level}')
        profile = make_risk_profile(student, risk_level=risk_level)
        return make_alert(student, profile, risk_level=risk_level)

    def test_medium_escalates_on_no_answer(self):
        self.assertTrue(should_escalate(self._alert('medium'), 'no_answer'))

    def test_medium_does_not_escalate_on_no_change(self):
        self.assertFalse(should_escalate(self._alert('medium'), 'no_change'))

    def test_high_escalates_on_no_change(self):
        self.assertTrue(should_escalate(self._alert('high'), 'no_change'))

    def test_critical_escalates_on_no_answer(self):
        self.assertTrue(should_escalate(self._alert('critical'), 'no_answer'))

    def test_commitment_never_escalates(self):
        for level in ['medium', 'high', 'critical']:
            with self.subTest(level=level):
                self.assertFalse(should_escalate(self._alert(level), 'commitment'))


class TestPriorityOrder(TestCase):

    def test_critical_is_1(self):
        self.assertEqual(get_priority_order('critical'), 1)

    def test_high_is_2(self):
        self.assertEqual(get_priority_order('high'), 2)

    def test_medium_is_3(self):
        self.assertEqual(get_priority_order('medium'), 3)

    def test_unknown_returns_fallback(self):
        # Nivel desconocido → retorna 4 (menor prioridad, nunca None)
        self.assertEqual(get_priority_order('nonexistent'), 4)


class TestGetNextActionForOutcome(TestCase):

    def test_commitment_mentions_followup(self):
        self.assertIn('compromiso', get_next_action_for_outcome('commitment').lower())

    def test_no_answer_mentions_family(self):
        self.assertIn('familiar', get_next_action_for_outcome('no_answer').lower())

    def test_unknown_outcome_returns_generic(self):
        text = get_next_action_for_outcome('invalid')
        self.assertGreater(len(text), 0)


# ---------------------------------------------------------------------------
# 2. Comando check_overdue_alerts
# ---------------------------------------------------------------------------

class TestCheckOverdueAlerts(TestCase):

    def setUp(self):
        self.student = make_student('OVR001')
        self.profile = make_risk_profile(self.student)

    def _overdue(self, sla_days, risk_level='high', status='new'):
        """Crea una alerta con created_at fuera del SLA."""
        alert = make_alert(self.student, self.profile,
                           risk_level=risk_level, status=status)
        past = timezone.now() - timedelta(days=sla_days + 1)
        Alert.objects.filter(pk=alert.pk).update(created_at=past)
        return Alert.objects.get(pk=alert.pk)

    def test_dry_run_does_not_change_status(self):
        alert = self._overdue(sla_days=2)
        call_command('check_overdue_alerts', '--dry-run', stdout=StringIO())
        alert.refresh_from_db()
        self.assertEqual(alert.status, 'new')

    def test_escalates_new_to_in_review(self):
        alert = self._overdue(sla_days=2, risk_level='high', status='new')
        call_command('check_overdue_alerts', stdout=StringIO())
        alert.refresh_from_db()
        self.assertEqual(alert.status, 'in_review')

    def test_adds_auto_note_on_escalation(self):
        alert = self._overdue(sla_days=2)
        call_command('check_overdue_alerts', stdout=StringIO())
        alert.refresh_from_db()
        self.assertIn('[AUTO', alert.notes)

    def test_in_review_keeps_status_but_gets_note(self):
        alert = self._overdue(sla_days=2, status='in_review')
        call_command('check_overdue_alerts', stdout=StringIO())
        alert.refresh_from_db()
        self.assertEqual(alert.status, 'in_review')
        self.assertIn('[AUTO', alert.notes)

    def test_non_overdue_alert_unchanged(self):
        # Alerta reciente: created_at = ahora → dentro del SLA
        alert = make_alert(self.student, self.profile, risk_level='high', status='new')
        call_command('check_overdue_alerts', stdout=StringIO())
        alert.refresh_from_db()
        self.assertEqual(alert.status, 'new')

    def test_semester_filter_ignores_other_semesters(self):
        alert = self._overdue(sla_days=2, status='new')
        # Filtrar por semestre que no existe
        call_command('check_overdue_alerts', '--semester', '2099-I', stdout=StringIO())
        alert.refresh_from_db()
        self.assertEqual(alert.status, 'new')


# ---------------------------------------------------------------------------
# 3. Preservación del estado de alerta en rescore (pipeline)
# ---------------------------------------------------------------------------

class TestAlertStatusPreservation(TestCase):

    def setUp(self):
        self.student = make_student('PRV001')
        self.profile = make_risk_profile(self.student, risk_level='high')

    def test_in_review_preserved_after_rescore(self):
        from ml.scoring.pipeline import _generate_alert_if_needed

        alert = _generate_alert_if_needed(
            self.student, self.profile, '2024-I', {'academic': 'structural'}
        )
        self.assertEqual(alert.status, 'new')

        alert.status = 'in_review'
        alert.save(update_fields=['status'])

        alert2 = _generate_alert_if_needed(
            self.student, self.profile, '2024-I', {'academic': 'both'}
        )
        self.assertEqual(alert2.pk, alert.pk, 'Should update existing alert')
        alert2.refresh_from_db()
        self.assertEqual(alert2.status, 'in_review')

    def test_resolved_alert_reactivated_on_rescore(self):
        from ml.scoring.pipeline import _generate_alert_if_needed

        alert = _generate_alert_if_needed(self.student, self.profile, '2024-I', {})
        alert.status = 'resolved'
        alert.save(update_fields=['status'])

        alert2 = _generate_alert_if_needed(self.student, self.profile, '2024-I', {})
        alert2.refresh_from_db()
        self.assertEqual(alert2.status, 'new')

    def test_low_risk_returns_none(self):
        from ml.scoring.pipeline import _generate_alert_if_needed

        low_profile = make_risk_profile(self.student, risk_level='low', semester='2024-II')
        result = _generate_alert_if_needed(self.student, low_profile, '2024-II', {})
        self.assertIsNone(result)
