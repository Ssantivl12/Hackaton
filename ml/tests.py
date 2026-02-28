"""
Tests del módulo ML del sistema IRA.

Cubre:
  - Modelos TrainingRun y ModelEvaluation
  - Lógica champion/challenger del comando retrain_models
"""

from unittest.mock import MagicMock, patch
from io import StringIO

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from ml.models import (
    AnomalyLayer,
    LayerModel,
    ModelEvaluation,
    StudentRiskProfile,
    TrainingRun,
)
from students.models import Student


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# 1. Modelos TrainingRun y ModelEvaluation
# ---------------------------------------------------------------------------

class TestTrainingRunModel(TestCase):

    def test_creation_defaults(self):
        run = TrainingRun.objects.create(
            trigger_source='manual',
            triggered_by='test_user',
            layers_attempted=['academic', 'engagement'],
        )
        self.assertEqual(run.status, 'running')
        self.assertEqual(run.layers_attempted, ['academic', 'engagement'])
        self.assertEqual(run.layers_activated, [])
        self.assertEqual(run.layers_rejected, [])
        self.assertIsNone(run.finished_at)

    def test_str_representation(self):
        run = TrainingRun.objects.create(layers_attempted=['academic'])
        self.assertIn('TrainingRun', str(run))
        self.assertIn('running', str(run))

    def test_ordering_by_started_at_desc(self):
        run1 = TrainingRun.objects.create(layers_attempted=['academic'])
        run2 = TrainingRun.objects.create(layers_attempted=['engagement'])
        latest = TrainingRun.objects.first()
        self.assertEqual(latest.pk, run2.pk)

    def test_update_status_completed(self):
        run = TrainingRun.objects.create(layers_attempted=['academic'])
        run.status = 'completed'
        run.finished_at = timezone.now()
        run.layers_activated = ['academic']
        run.save()
        run.refresh_from_db()
        self.assertEqual(run.status, 'completed')
        self.assertIsNotNone(run.finished_at)


class TestModelEvaluationModel(TestCase):

    def setUp(self):
        self.layer = make_layer('academic')
        self.run = TrainingRun.objects.create(layers_attempted=['academic'])

    def test_evaluation_activated(self):
        champion   = make_layer_model(self.layer, version=1, silhouette=0.50, is_active=False)
        challenger = make_layer_model(self.layer, version=2, silhouette=0.60, is_active=True)

        ev = ModelEvaluation.objects.create(
            training_run          = self.run,
            challenger            = challenger,
            champion              = champion,
            challenger_silhouette = 0.60,
            challenger_n_clusters = 3,
            challenger_n_samples  = 500,
            champion_silhouette   = 0.50,
            champion_n_clusters   = 3,
            champion_n_samples    = 480,
            silhouette_delta      = 0.10,
            outcome               = 'activated',
        )
        self.assertEqual(ev.outcome, 'activated')
        self.assertAlmostEqual(ev.silhouette_delta, 0.10)

    def test_evaluation_first_model_no_champion(self):
        challenger = make_layer_model(self.layer, version=1, silhouette=0.55, is_active=True)
        ev = ModelEvaluation.objects.create(
            training_run          = self.run,
            challenger            = challenger,
            champion              = None,
            challenger_silhouette = 0.55,
            challenger_n_clusters = 3,
            challenger_n_samples  = 500,
            silhouette_delta      = None,
            outcome               = 'first_model',
        )
        self.assertIsNone(ev.champion)
        self.assertEqual(ev.outcome, 'first_model')

    def test_str_representation(self):
        challenger = make_layer_model(self.layer, version=1)
        ev = ModelEvaluation.objects.create(
            training_run          = self.run,
            challenger            = challenger,
            challenger_silhouette = 0.55,
            challenger_n_clusters = 3,
            challenger_n_samples  = 500,
            silhouette_delta      = 0.05,
            outcome               = 'activated',
        )
        text = str(ev)
        self.assertIn('academic', text)
        self.assertIn('activated', text)


# ---------------------------------------------------------------------------
# 2. Lógica champion/challenger (retrain_models)
# ---------------------------------------------------------------------------

class TestChampionChallengerLogic(TestCase):
    """
    Prueba la lógica de activación/rechazo del challenger
    sin ejecutar el pipeline de entrenamiento real.
    Mockea train_layer, save_layer_artifacts y _save_to_db.
    """

    FAKE_ARTIFACTS = {
        'n_clusters':          3,
        'silhouette_score':    0.60,
        'silhouette_by_k':     {3: 0.60},
        'cluster_risk_labels': {0: 'low', 1: 'medium', 2: 'high'},
        'dropout_by_cluster':  {0: 0.05, 1: 0.30, 2: 0.65},
        'cluster_counts':      {0: 100, 1: 200, 2: 50},
        'centroids':           {0: {}, 1: {}, 2: {}},
        'feature_names':       ['gpa', 'failed_units'],
        'n_samples':           350,
        'contamination':       0.05,
        'if_score_min':        -0.5,
        'if_score_max':         0.5,
        'anomaly_scores':      [],
        'cluster_labels':      [],
    }

    def setUp(self):
        self.layer = make_layer('academic')

    def _run_retrain(self, extra_args=None, challenger_silhouette=0.60):
        """Ejecuta retrain_models con mocks del pipeline ML."""
        fake_artifacts = dict(self.FAKE_ARTIFACTS)
        fake_artifacts['silhouette_score'] = challenger_silhouette

        from django.core.management import call_command

        with patch('ml.management.commands.retrain_models.load_uci_dataset') as mock_ds, \
             patch('ml.management.commands.retrain_models.prepare_layer_features') as mock_feat, \
             patch('ml.management.commands.retrain_models.train_layer') as mock_train, \
             patch('ml.management.commands.retrain_models.save_layer_artifacts') as mock_save, \
             patch('ml.management.commands.retrain_models._save_to_db') as mock_db, \
             patch('ml.management.commands.retrain_models._get_next_version') as mock_ver:

            import pandas as pd
            mock_ds.return_value = pd.DataFrame({'Target': ['Dropout'] * 10})
            mock_feat.return_value = pd.DataFrame({'gpa': [3.0] * 10})
            mock_train.return_value = fake_artifacts
            mock_save.return_value = '/tmp/ml_artifacts/academic/v2'
            mock_ver.return_value = 2

            # _save_to_db debe retornar (LayerModel, old_champion)
            challenger_obj = make_layer_model(
                self.layer, version=2,
                silhouette=challenger_silhouette,
                is_active=False,
            )
            mock_db.return_value = (challenger_obj, None)

            out = StringIO()
            args = ['--layer', 'academic'] + (extra_args or [])
            call_command('retrain_models', *args, stdout=out)
            return out.getvalue(), challenger_obj

    def test_first_model_always_activated(self):
        """Sin champion previo, el challenger siempre se activa."""
        _, challenger = self._run_retrain()
        challenger.refresh_from_db()
        self.assertTrue(challenger.is_active)

    def test_challenger_beats_champion_by_delta(self):
        """Challenger con silhouette mejor en ≥ 0.01 → activado."""
        champion = make_layer_model(self.layer, version=1, silhouette=0.50, is_active=True)

        # mock_db debe devolver el champion existente
        with patch('ml.management.commands.retrain_models.load_uci_dataset') as mock_ds, \
             patch('ml.management.commands.retrain_models.prepare_layer_features') as mock_feat, \
             patch('ml.management.commands.retrain_models.train_layer') as mock_train, \
             patch('ml.management.commands.retrain_models.save_layer_artifacts') as mock_save, \
             patch('ml.management.commands.retrain_models._save_to_db') as mock_db, \
             patch('ml.management.commands.retrain_models._get_next_version') as mock_ver:

            import pandas as pd
            fake = dict(self.FAKE_ARTIFACTS, silhouette_score=0.60)
            mock_ds.return_value = pd.DataFrame({'Target': ['Dropout'] * 10})
            mock_feat.return_value = pd.DataFrame({'gpa': [3.0] * 10})
            mock_train.return_value = fake
            mock_save.return_value = '/tmp/ml_artifacts/academic/v2'
            mock_ver.return_value = 2

            challenger = make_layer_model(self.layer, version=2, silhouette=0.60, is_active=False)
            mock_db.return_value = (challenger, champion)

            call_command('retrain_models', '--layer', 'academic', stdout=StringIO())

        challenger.refresh_from_db()
        champion.refresh_from_db()
        self.assertTrue(challenger.is_active, 'Challenger should be activated')
        self.assertFalse(champion.is_active, 'Champion should be deactivated')

    def test_challenger_rejected_below_delta(self):
        """Challenger con delta < min_delta → champion se mantiene."""
        champion = make_layer_model(self.layer, version=1, silhouette=0.60, is_active=True)

        with patch('ml.management.commands.retrain_models.load_uci_dataset') as mock_ds, \
             patch('ml.management.commands.retrain_models.prepare_layer_features') as mock_feat, \
             patch('ml.management.commands.retrain_models.train_layer') as mock_train, \
             patch('ml.management.commands.retrain_models.save_layer_artifacts') as mock_save, \
             patch('ml.management.commands.retrain_models._save_to_db') as mock_db, \
             patch('ml.management.commands.retrain_models._get_next_version') as mock_ver:

            import pandas as pd
            # challenger silhouette = 0.605 → delta = 0.005 < 0.01
            fake = dict(self.FAKE_ARTIFACTS, silhouette_score=0.605)
            mock_ds.return_value = pd.DataFrame({'Target': ['Dropout'] * 10})
            mock_feat.return_value = pd.DataFrame({'gpa': [3.0] * 10})
            mock_train.return_value = fake
            mock_save.return_value = '/tmp/ml_artifacts/academic/v2'
            mock_ver.return_value = 2

            challenger = make_layer_model(self.layer, version=2, silhouette=0.605, is_active=False)
            mock_db.return_value = (challenger, champion)

            call_command('retrain_models', '--layer', 'academic',
                         '--min-delta', '0.01', stdout=StringIO())

        challenger.refresh_from_db()
        champion.refresh_from_db()
        self.assertFalse(challenger.is_active, 'Challenger should be rejected')
        self.assertTrue(champion.is_active, 'Champion should remain active')

    def test_dry_run_does_not_activate(self):
        """--dry-run no debe crear TrainingRun ni activar modelos."""
        out, _ = self._run_retrain(extra_args=['--dry-run'])
        self.assertIn('DRY RUN', out)
        self.assertEqual(TrainingRun.objects.count(), 0,
                         'dry-run should not create TrainingRun')

    def test_training_run_created_on_success(self):
        """Una ejecución exitosa debe crear un TrainingRun completado."""
        self._run_retrain()
        self.assertEqual(TrainingRun.objects.count(), 1)
        run = TrainingRun.objects.first()
        self.assertIn(run.status, ['completed', 'partial'])
