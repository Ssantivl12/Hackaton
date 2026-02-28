"""
Management command: python manage.py train_model

Options:
  --layer <name>    Train only one layer (academic|engagement|financial|enrollment)
  --force-download  Re-download UCI dataset
  --quiet           Suppress detailed output

Dataset source priority:
  1) ml_artifacts/datasets/Dataset_Entrenamiento_IRA.xlsx
  2) UCI fallback dataset
"""

from django.core.management.base import BaseCommand, CommandError

from ml.training.dataset import LAYER_CONFIG, download_dataset
from ml.training.pipeline import run_full_pipeline, run_single_layer


class Command(BaseCommand):
    help = (
        'Entrena los modelos KMeans + IsolationForest del sistema IRA '
        '(usa Dataset_Entrenamiento_IRA.xlsx si existe; si no, UCI).'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--layer',
            type=str,
            choices=list(LAYER_CONFIG.keys()),
            help='Entrenar solo una capa especifica',
        )
        parser.add_argument(
            '--force-download',
            action='store_true',
            help='Re-descarga el dataset aunque ya exista localmente',
        )
        parser.add_argument(
            '--quiet',
            action='store_true',
            help='Suprime el output detallado del pipeline',
        )

    def handle(self, *args, **options):
        verbose = not options['quiet']

        if options['force_download']:
            self.stdout.write('Forzando re-descarga del dataset UCI...')
            download_dataset(force=True)

        self.stdout.write(self.style.MIGRATE_HEADING('\nIniciando pipeline de entrenamiento IRA...\n'))

        try:
            if options['layer']:
                artifacts = run_single_layer(options['layer'], verbose=verbose)
                self._print_layer_summary(
                    {
                        options['layer']: {
                            'n_clusters': artifacts['n_clusters'],
                            'silhouette': artifacts['silhouette_score'],
                            'cluster_risks': artifacts['cluster_risk_labels'],
                            'dropout_by_cluster': artifacts['dropout_by_cluster'],
                            'n_samples': artifacts['n_samples'],
                        }
                    }
                )
            else:
                results = run_full_pipeline(verbose=verbose)
                self._print_layer_summary(results)

        except Exception as exc:
            raise CommandError(f'Error durante el entrenamiento: {exc}') from exc

        self.stdout.write(self.style.SUCCESS('\nEntrenamiento completado exitosamente.\n'))

    def _print_layer_summary(self, results: dict):
        self.stdout.write(self.style.MIGRATE_HEADING('\n  Resumen por capa:'))
        self.stdout.write(f"  {'Capa':<15} {'k':>4}  {'Silhouette':>12}  {'Riesgo / Cluster'}")
        self.stdout.write('  ' + '-' * 70)
        for layer, m in results.items():
            risks = ' | '.join(f"C{cid}={label}" for cid, label in m['cluster_risks'].items())
            self.stdout.write(
                f"  {layer:<15} {m['n_clusters']:>4}  {m['silhouette']:>12.4f}  {risks}"
            )
        self.stdout.write('')
