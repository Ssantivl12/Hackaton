"""
Management command: retrain_models

Continuous retraining with champion/challenger logic.
"""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from ml.training.dataset import LAYER_CONFIG, load_uci_dataset, prepare_layer_features
from ml.training.pipeline import _get_next_version, _save_to_db
from ml.training.trainer import save_layer_artifacts, train_layer


class Command(BaseCommand):
    help = 'Reentrenamiento champion/challenger de modelos IRA.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--layer',
            type=str,
            choices=list(LAYER_CONFIG.keys()),
            default=None,
            help='Reentrenar solo la capa indicada. Si se omite, se reentrenan todas.',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Entrena y evalua pero no activa ningun modelo ni persiste cambios.',
        )
        parser.add_argument(
            '--force-activate',
            action='store_true',
            help='Activa el challenger aunque no supere al champion.',
        )
        parser.add_argument(
            '--min-delta',
            type=float,
            default=0.01,
            help='Mejora minima en silhouette_score para activar el challenger (default: 0.01).',
        )
        parser.add_argument(
            '--triggered-by',
            type=str,
            default='manage.py retrain_models',
            help='Identificador del proceso/usuario que disparo el reentrenamiento.',
        )

    def handle(self, *args, **options):
        from ml.models import TrainingRun

        dry_run = options['dry_run']
        force_activate = options['force_activate']
        min_delta = options['min_delta']
        layer_filter = options['layer']
        triggered_by = options['triggered_by']

        layers_to_train = (
            {layer_filter: LAYER_CONFIG[layer_filter]}
            if layer_filter
            else dict(LAYER_CONFIG)
        )

        mode_label = '[DRY RUN]' if dry_run else ('[FORCE]' if force_activate else '')
        self.stdout.write(self.style.MIGRATE_HEADING('\n' + '=' * 54))
        self.stdout.write(
            self.style.MIGRATE_HEADING(f'IRA - Reentrenamiento Continuo {mode_label}')
        )
        self.stdout.write(
            self.style.MIGRATE_HEADING(timezone.now().strftime('%Y-%m-%d %H:%M'))
        )
        self.stdout.write(self.style.MIGRATE_HEADING('=' * 54 + '\n'))

        if dry_run:
            self.stdout.write(
                self.style.WARNING(
                    '  Modo DRY RUN: no se activaran modelos ni se guardara TrainingRun.\n'
                )
            )

        # Infer trigger_source from triggered_by prefix ('auto:import', 'auto:scheduled', …)
        if triggered_by.startswith('auto:import'):
            trigger_source = 'import'
        elif triggered_by.startswith('auto:scheduled'):
            trigger_source = 'scheduled'
        else:
            trigger_source = 'manual'

        run = None
        if not dry_run:
            run = TrainingRun.objects.create(
                trigger_source=trigger_source,
                triggered_by=triggered_by,
                status='running',
                layers_attempted=list(layers_to_train.keys()),
            )
            self.stdout.write(f'  TrainingRun #{run.pk} creado.\n')

        self.stdout.write('  Cargando dataset UCI...')
        try:
            df = load_uci_dataset()
        except Exception as exc:
            if run:
                run.status = 'failed'
                run.finished_at = timezone.now()
                run.error_detail = str(exc)
                run.save()
            raise CommandError(f'Error cargando dataset: {exc}') from exc
        self.stdout.write(self.style.SUCCESS(f'  Dataset cargado: {len(df)} filas\n'))

        layers_activated = []
        layers_rejected = []
        layers_failed = []

        for layer_name, config in layers_to_train.items():
            self.stdout.write(self.style.MIGRATE_HEADING(f'\n-- Capa: {layer_name.upper()}'))
            try:
                result = self._process_layer(
                    layer_name, config, df, run, dry_run, force_activate, min_delta
                )
                if result == 'activated':
                    layers_activated.append(layer_name)
                elif result == 'rejected':
                    layers_rejected.append(layer_name)
                elif result == 'first_model':
                    layers_activated.append(layer_name)
            except Exception as exc:
                layers_failed.append(layer_name)
                self.stdout.write(self.style.ERROR(f'  ERROR en {layer_name}: {exc}'))
                if run:
                    run.error_detail += f'\n[{layer_name}] {exc}'

        if run:
            run.layers_activated = layers_activated
            run.layers_rejected = layers_rejected
            run.finished_at = timezone.now()
            run.status = (
                'failed' if len(layers_failed) == len(layers_to_train) else
                'partial' if layers_failed else
                'completed'
            )
            run.save()

        self.stdout.write('\n' + '-' * 52)
        self.stdout.write(self.style.MIGRATE_HEADING('  Resumen del reentrenamiento:'))
        self.stdout.write(f'  Activadas : {layers_activated or "-"}')
        self.stdout.write(f'  Rechazadas: {layers_rejected or "-"}')
        if layers_failed:
            self.stdout.write(self.style.ERROR(f'  Con error : {layers_failed}'))

        if not dry_run and run:
            status_style = self.style.SUCCESS if run.status == 'completed' else self.style.WARNING
            self.stdout.write(status_style(f'\n  TrainingRun #{run.pk} -> {run.status.upper()}'))
        self.stdout.write('')

    def _process_layer(self, layer_name, config, df, run, dry_run, force_activate, min_delta) -> str:
        """
        Train, compare and optionally activate challenger model for one layer.

        Returns:
            'activated' | 'rejected' | 'first_model' | 'dry_run'
        """
        from ml.models import AnomalyLayer, LayerModel, ModelEvaluation

        features_df = prepare_layer_features(df, layer_name)
        self.stdout.write(f'  Features ({len(features_df.columns)}): {list(features_df.columns)}')
        self.stdout.write('  Entrenando KMeans + Isolation Forest...')

        artifacts = train_layer(features_df, layer_name, target_series=df['Target'])

        c_silhouette = artifacts['silhouette_score']
        c_clusters = artifacts['n_clusters']
        c_samples = artifacts['n_samples']

        self.stdout.write(
            f'  Challenger -> silhouette={c_silhouette:.4f} | k={c_clusters} | n={c_samples}'
        )

        try:
            layer_obj = AnomalyLayer.objects.get(name=layer_name)
            champion = LayerModel.objects.filter(layer=layer_obj, is_active=True).first()
        except AnomalyLayer.DoesNotExist:
            champion = None

        if champion:
            p_silhouette = champion.silhouette_score or 0.0
            delta = round(c_silhouette - p_silhouette, 6)
            self.stdout.write(
                f'  Champion   -> silhouette={p_silhouette:.4f} | k={champion.n_clusters} | v{champion.version}'
            )
            self.stdout.write(
                f'  Delta silhouette = {delta:+.4f} (umbral: {min_delta:+.4f})'
            )
        else:
            delta = None
            self.stdout.write('  Sin champion previo - primer modelo de la capa.')

        if dry_run:
            if champion is None:
                decision_label = 'SE ACTIVARIA (primer modelo)'
            elif force_activate:
                decision_label = 'SE ACTIVARIA (force)'
            elif delta >= min_delta:
                decision_label = f'SE ACTIVARIA (delta={delta:+.4f} >= {min_delta})'
            else:
                decision_label = f'RECHAZADO (delta={delta:+.4f} < {min_delta})'
            self.stdout.write(self.style.WARNING(f'  [DRY RUN] {decision_label}'))
            return 'dry_run'

        version = _get_next_version(layer_name)
        artifacts_path = save_layer_artifacts(artifacts, layer_name, version, settings.BASE_DIR)
        challenger_obj, _ = _save_to_db(
            layer_name,
            config,
            artifacts,
            version,
            artifacts_path,
            activate_immediately=False,
        )
        self.stdout.write(f'  Artefactos guardados -> v{version} ({artifacts_path})')

        if champion is None:
            outcome = 'first_model'
            self._activate_challenger(challenger_obj, old_champion=None)
            self.stdout.write(self.style.SUCCESS('  Activado (primer modelo).'))

        elif force_activate:
            outcome = 'forced'
            self._activate_challenger(challenger_obj, old_champion=champion)
            self.stdout.write(self.style.WARNING('  Activado (forzado por usuario).'))

        elif delta >= min_delta:
            outcome = 'activated'
            self._activate_challenger(challenger_obj, old_champion=champion)
            self.stdout.write(
                self.style.SUCCESS(
                    f'  Activado (delta={delta:+.4f} >= {min_delta}). Champion v{champion.version} desactivado.'
                )
            )

        else:
            outcome = 'rejected'
            self.stdout.write(
                self.style.WARNING(
                    f'  Rechazado (delta={delta:+.4f} < {min_delta}). Champion v{champion.version} se mantiene activo.'
                )
            )

        if run:
            notes = f'min_delta={min_delta} | force={force_activate}'
            ModelEvaluation.objects.create(
                training_run=run,
                challenger=challenger_obj,
                champion=champion,
                challenger_silhouette=c_silhouette,
                challenger_n_clusters=c_clusters,
                challenger_n_samples=c_samples,
                champion_silhouette=champion.silhouette_score if champion else None,
                champion_n_clusters=champion.n_clusters if champion else None,
                champion_n_samples=champion.n_samples if champion else None,
                silhouette_delta=delta,
                outcome=outcome,
                notes=notes,
            )

        return outcome

    def _activate_challenger(self, challenger, old_champion):
        """Deactivate old champion (if any) and activate challenger."""
        if old_champion:
            old_champion.is_active = False
            old_champion.save(update_fields=['is_active'])
        challenger.is_active = True
        challenger.save(update_fields=['is_active'])
