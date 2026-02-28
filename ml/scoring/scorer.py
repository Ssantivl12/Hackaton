"""
Scorer por capa y agregador global de riesgo.

Doble pista por capa:
  Pista A (estructural)  → cluster_risk_score del clúster asignado
  Pista B (conductual)   → anomaly_score del Isolation Forest

Score global → suma ponderada de capas activas → risk_level
"""

import numpy as np
from pathlib import Path

from ml.training.trainer import RISK_SCORE_MAP, load_layer_artifacts

# Umbrales para trigger_type
STRUCTURAL_THRESHOLD = 0.70   # cluster_risk_score mínimo para Pista A
BEHAVIORAL_THRESHOLD  = 0.65  # anomaly_score mínimo para Pista B (subido de 0.50 → menos falsos positivos)

# Umbrales de risk_level global (recalibrados: distribución más realista)
RISK_THRESHOLDS = {
    'critical': 0.82,  # era 0.75 — requiere señal fuerte en ambas pistas
    'high':     0.62,  # era 0.55 — requiere cluster alto Y anomalía moderada
    'medium':   0.38,  # era 0.30 — evita que casi todos sean medium+
}

# Pesos de combinación Pista A (estructural) vs Pista B (conductual)
# El cluster KMeans tiene mayor credibilidad que el IF fuera de distribución de entrenamiento
STRUCTURAL_WEIGHT = 0.65
BEHAVIORAL_WEIGHT  = 0.35


# ---------------------------------------------------------------------------
# Scoring de una sola capa
# ---------------------------------------------------------------------------

def score_single_layer(features_df, layer_model) -> dict:
    """
    Aplica los modelos entrenados a un único vector de features.

    Args:
        features_df: DataFrame de 1 fila con las features de la capa.
        layer_model: instancia de ml.models.LayerModel (activo).

    Returns:
        dict con cluster_id, cluster_risk_score, anomaly_score,
              final_layer_score, trigger_type, cluster_profile_id
    """
    # Cargar artefactos desde disco. Usar Path.parent evita problemas de separador
    # en Windows (e.g., "\" en vez de "/").
    artifacts_dir = Path(layer_model.scaler_path).parent
    artifacts = load_layer_artifacts(str(artifacts_dir))
    scaler   = artifacts['scaler']
    kmeans   = artifacts['kmeans']
    iforest  = artifacts['iforest']
    imputer  = artifacts['imputer']
    metadata = artifacts['metadata']

    # Alinear columnas al orden de entrenamiento
    import pandas as pd
    expected_features = metadata['feature_names']
    for col in expected_features:
        if col not in features_df.columns:
            features_df[col] = np.nan
    # Pasar DataFrame con nombres para que KNNImputer no lance warning
    X_df = features_df[expected_features].astype(float)

    # Pipeline: impute → scale
    X_imputed = imputer.transform(X_df)
    X_scaled  = scaler.transform(X_imputed)

    # Pista A: cluster assignment → cluster_risk_score
    cluster_id  = int(kmeans.predict(X_scaled)[0])
    risk_label  = metadata['cluster_risk_labels'].get(str(cluster_id), 'medium')
    cluster_risk_score = RISK_SCORE_MAP[risk_label]

    # Recuperar ClusterProfile para FK
    from ml.models import ClusterProfile
    cluster_profile = ClusterProfile.objects.filter(
        layer_model=layer_model, cluster_id=cluster_id
    ).first()

    # Pista B: anomaly_score (normalizado con bounds del entrenamiento)
    raw_if_score = float(iforest.decision_function(X_scaled)[0])
    if_min = metadata['if_score_min']
    if_max = metadata['if_score_max']
    anomaly_score = 1.0 - ((raw_if_score - if_min) / (if_max - if_min + 1e-8))
    anomaly_score = float(np.clip(anomaly_score, 0.0, 1.0))

    # Combinación de pistas: promedio ponderado (antes era max, que inflaba scores)
    # Structural tiene más peso porque el cluster se entrenó con datos reales de dropout
    final_layer_score = (
        STRUCTURAL_WEIGHT * cluster_risk_score
        + BEHAVIORAL_WEIGHT * anomaly_score
    )
    # Bonus solo cuando ambas señales son fuertes — el bonus es proporcional, no fijo
    both_active = (cluster_risk_score >= STRUCTURAL_THRESHOLD
                   and anomaly_score >= BEHAVIORAL_THRESHOLD)
    if both_active:
        final_layer_score = min(1.0, final_layer_score + 0.05)  # era +0.10

    # Tipo de trigger
    structural = cluster_risk_score >= STRUCTURAL_THRESHOLD
    behavioral = anomaly_score >= BEHAVIORAL_THRESHOLD
    if structural and behavioral:
        trigger_type = 'both'
    elif structural:
        trigger_type = 'structural'
    elif behavioral:
        trigger_type = 'behavioral'
    else:
        trigger_type = 'none'

    return {
        'cluster_id':          cluster_id,
        'cluster_profile':     cluster_profile,
        'cluster_risk_score':  cluster_risk_score,
        'anomaly_score':       round(anomaly_score, 4),
        'final_layer_score':   round(final_layer_score, 4),
        'trigger_type':        trigger_type,
    }


# ---------------------------------------------------------------------------
# Agregador global
# ---------------------------------------------------------------------------

def aggregate_risk_scores(layer_results: dict) -> dict:
    """
    Combina los scores de todas las capas en un risk_score global.

    Args:
        layer_results: {layer_name: {final_layer_score, trigger_type, weight, ...}}

    Returns:
        dict con total_risk_score, risk_level, triggered_layer_names
    """
    triggered = {
        name: data for name, data in layer_results.items()
        if data['trigger_type'] != 'none'
    }

    if not triggered:
        # Sin capas activas: tomar el mínimo score de todas las capas
        min_score = min(d['final_layer_score'] for d in layer_results.values()) if layer_results else 0.0
        return {
            'total_risk_score':   round(min_score, 4),
            'risk_level':         'low',
            'triggered_layer_names': [],
        }

    # Suma ponderada normalizada por el peso de las capas activas
    total_weight = sum(data['weight'] for data in triggered.values())
    total_risk_score = sum(
        data['final_layer_score'] * data['weight']
        for data in triggered.values()
    ) / total_weight

    # Determinar risk_level base
    if total_risk_score >= RISK_THRESHOLDS['critical']:
        risk_level = 'critical'
    elif total_risk_score >= RISK_THRESHOLDS['high']:
        risk_level = 'high'
    elif total_risk_score >= RISK_THRESHOLDS['medium']:
        risk_level = 'medium'
    else:
        risk_level = 'low'

    # Override: si 'both' se activa en una capa de peso >= 0.35 → mínimo HIGH
    # (umbral de peso subido de 0.25 a 0.35 para reducir escalaciones agresivas)
    for name, data in triggered.items():
        if data['trigger_type'] == 'both' and data['weight'] >= 0.35:
            if risk_level == 'medium':
                risk_level = 'high'
            break

    return {
        'total_risk_score':      round(float(total_risk_score), 4),
        'risk_level':            risk_level,
        'triggered_layer_names': list(triggered.keys()),
    }
