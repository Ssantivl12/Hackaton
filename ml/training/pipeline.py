"""
Orchestrator for IRA training pipeline.
Connects dataset -> trainer -> DB -> artifact storage.
"""

from django.conf import settings
from django.utils import timezone

from .dataset import LAYER_CONFIG, load_uci_dataset, prepare_layer_features
from .trainer import RISK_SCORE_MAP, save_layer_artifacts, train_layer


def run_full_pipeline(verbose: bool = True) -> dict:
    """
    Execute full training pipeline:
      1. Load UCI dataset
      2. For each layer: prepare features -> train -> save artifacts -> persist in DB
    Returns metrics per layer.
    """
    log = print if verbose else (lambda *a, **kw: None)

    log('=' * 60)
    log('PIPELINE DE ENTRENAMIENTO IRA')
    log('=' * 60)

    log('\n[1/2] Cargando dataset UCI...')
    df = load_uci_dataset()
    target = df['Target']

    results = {}

    for layer_name, config in LAYER_CONFIG.items():
        log(f"\n{'-' * 50}")
        log(f"Capa: {config['display_name'].upper()}")
        log(f"{'-' * 50}")

        features_df = prepare_layer_features(df, layer_name)
        log(f"Features ({len(features_df.columns)}): {list(features_df.columns)}")

        log('Entrenando KMeans + Isolation Forest...')
        artifacts = train_layer(features_df, layer_name, target_series=target)

        log(f"  K optimo        : {artifacts['n_clusters']}")
        log(f"  Silhouette      : {artifacts['silhouette_score']}")
        log(f"  Silhouette/k    : {artifacts['silhouette_by_k']}")
        log(f"  Riesgo/cluster  : {artifacts['cluster_risk_labels']}")
        log(f"  Dropout/cluster : {artifacts['dropout_by_cluster']}")
        log(f"  Dist. clusters  : {artifacts['cluster_counts']}")

        version = _get_next_version(layer_name)
        artifacts_path = save_layer_artifacts(artifacts, layer_name, version, settings.BASE_DIR)
        log(f'  Artefactos -> {artifacts_path}')

        _save_to_db(layer_name, config, artifacts, version, artifacts_path)
        log('  BD OK')

        results[layer_name] = {
            'n_clusters': artifacts['n_clusters'],
            'silhouette': artifacts['silhouette_score'],
            'cluster_risks': artifacts['cluster_risk_labels'],
            'dropout_by_cluster': artifacts['dropout_by_cluster'],
            'n_samples': artifacts['n_samples'],
        }

    log(f"\n{'=' * 60}")
    log('ENTRENAMIENTO COMPLETADO')
    log(f"{'=' * 60}\n")
    return results


def run_single_layer(layer_name: str, verbose: bool = True) -> dict:
    """Train only the specified layer."""
    if layer_name not in LAYER_CONFIG:
        raise ValueError(f"Capa '{layer_name}' no existe. Opciones: {list(LAYER_CONFIG.keys())}")

    log = print if verbose else (lambda *a, **kw: None)
    log(f'Entrenando capa: {layer_name}')

    df = load_uci_dataset()
    features_df = prepare_layer_features(df, layer_name)
    artifacts = train_layer(features_df, layer_name, target_series=df['Target'])

    version = _get_next_version(layer_name)
    artifacts_path = save_layer_artifacts(artifacts, layer_name, version, settings.BASE_DIR)
    _save_to_db(layer_name, LAYER_CONFIG[layer_name], artifacts, version, artifacts_path)

    log(f"Listo. Silhouette={artifacts['silhouette_score']} | k={artifacts['n_clusters']}")
    return artifacts


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _get_next_version(layer_name: str) -> int:
    from ml.models import AnomalyLayer, LayerModel

    try:
        layer = AnomalyLayer.objects.get(name=layer_name)
        last = LayerModel.objects.filter(layer=layer).order_by('-version').first()
        return (last.version + 1) if last else 1
    except AnomalyLayer.DoesNotExist:
        return 1


def _save_to_db(
    layer_name: str,
    config: dict,
    artifacts: dict,
    version: int,
    artifacts_path: str,
    activate_immediately: bool = True,
):
    """
    Persist AnomalyLayer, LayerModel and ClusterProfiles in DB.

    Args:
        activate_immediately: if True (original behavior), deactivate previous
            versions and activate new model. If False, create as inactive and
            let caller decide activation (champion/challenger).

    Returns:
        tuple (LayerModel, old_champion_or_None)
    """
    from pathlib import Path

    from ml.models import AnomalyLayer, ClusterProfile, LayerModel

    layer, _ = AnomalyLayer.objects.update_or_create(
        name=layer_name,
        defaults={
            'display_name': config['display_name'],
            'weight': config['weight'],
            'features': artifacts['feature_names'],
            'description': config['description'],
            'is_active': True,
        },
    )

    old_champion = LayerModel.objects.filter(layer=layer, is_active=True).first()

    if activate_immediately:
        LayerModel.objects.filter(layer=layer).update(is_active=False)

    base = Path(artifacts_path)
    layer_model = LayerModel.objects.create(
        layer=layer,
        version=version,
        scaler_path=str(base / 'scaler.pkl'),
        kmeans_path=str(base / 'kmeans.pkl'),
        iforest_path=str(base / 'iforest.pkl'),
        n_clusters=artifacts['n_clusters'],
        silhouette_score=artifacts['silhouette_score'],
        contamination=artifacts['contamination'],
        n_samples=artifacts['n_samples'],
        trained_on=timezone.now(),
        is_active=activate_immediately,
    )

    for cluster_id, risk_label in artifacts['cluster_risk_labels'].items():
        ClusterProfile.objects.create(
            layer_model=layer_model,
            cluster_id=int(cluster_id),
            centroid_values=artifacts['centroids'][int(cluster_id)],
            risk_label=risk_label,
            cluster_risk_score=RISK_SCORE_MAP[risk_label],
            auto_labeled=True,
            student_count=artifacts['cluster_counts'].get(int(cluster_id), 0),
        )

    return layer_model, old_champion
