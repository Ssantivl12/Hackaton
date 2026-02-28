"""
Entrenamiento de KMeans + IsolationForest por capa.
Implementa la arquitectura de doble pista:
  Pista A — Riesgo estructural: etiqueta de clúster basada en tasa de dropout
  Pista B — Anomalía de comportamiento: Isolation Forest
"""

from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.ensemble import IsolationForest
from sklearn.impute import KNNImputer
from sklearn.metrics import silhouette_score
from sklearn.preprocessing import RobustScaler

RISK_SCORE_MAP = {'low': 0.10, 'medium': 0.40, 'high': 0.70, 'critical': 1.00}


# ---------------------------------------------------------------------------
# Elbow Method: selección automática de k
# ---------------------------------------------------------------------------

def find_optimal_k(X_scaled: np.ndarray, k_range=range(2, 8)) -> tuple[int, dict]:
    """
    Evalúa el Silhouette Score para cada k y retorna el óptimo.
    Retorna: (k_óptimo, {k: silhouette_score})
    """
    scores = {}
    for k in k_range:
        km = KMeans(n_clusters=k, init='k-means++', n_init=10, random_state=42)
        labels = km.fit_predict(X_scaled)
        if len(set(labels)) > 1:
            scores[k] = round(silhouette_score(X_scaled, labels), 4)
    if not scores:
        # No se pudo separar en clusters (datos sin varianza suficiente)
        return min(k_range), {}
    best_k = max(scores, key=scores.get)
    return best_k, scores


# ---------------------------------------------------------------------------
# Etiquetado de clústeres por tasa de dropout (Pista A)
# ---------------------------------------------------------------------------

def label_clusters_by_dropout(
    cluster_labels: np.ndarray,
    target_series: pd.Series,
    n_clusters: int,
) -> dict[int, str]:
    """
    Etiqueta cada clúster según la proporción de estudiantes con Target='Dropout'.

    Umbrales (recalibrados para distribucion mas realista):
      >= 70%  → critical  (antes 60%: umbral muy agresivo con dataset ~32% dropout)
      >= 50%  → high      (antes 40%)
      >= 30%  → medium    (antes 20%)
      <  30%  → low
    """
    is_dropout = (target_series == 'Dropout').values
    result = {}
    for cid in range(n_clusters):
        mask = cluster_labels == cid
        if not mask.any():
            result[cid] = 'low'
            continue
        dropout_rate = is_dropout[mask].mean()
        if dropout_rate >= 0.70:
            result[cid] = 'critical'
        elif dropout_rate >= 0.50:
            result[cid] = 'high'
        elif dropout_rate >= 0.30:
            result[cid] = 'medium'
        else:
            result[cid] = 'low'
    return result


# ---------------------------------------------------------------------------
# Entrenamiento de una capa
# ---------------------------------------------------------------------------

def train_layer(
    features_df: pd.DataFrame,
    layer_name: str,
    target_series: pd.Series | None = None,
    contamination: float = 0.08,
) -> dict:
    """
    Pipeline de entrenamiento completo para una capa:
      1. KNNImputer (valores faltantes)
      2. RobustScaler (escala resistente a outliers)
      3. KMeans con k óptimo por Silhouette
      4. IsolationForest (anomalías)
      5. Etiquetado de clústeres por tasa de dropout

    Retorna dict con todos los artefactos y métricas.
    """
    feature_names = list(features_df.columns)

    # 1. Imputación
    imputer = KNNImputer(n_neighbors=5)
    X_imputed = imputer.fit_transform(features_df)

    # 2. Escalado robusto
    scaler = RobustScaler(quantile_range=(25.0, 75.0))
    X_scaled = scaler.fit_transform(X_imputed)

    # 3. K óptimo + KMeans
    optimal_k, sil_by_k = find_optimal_k(X_scaled)
    kmeans = KMeans(n_clusters=optimal_k, init='k-means++', n_init=10, random_state=42)
    cluster_labels = kmeans.fit_predict(X_scaled)
    n_unique_clusters = len(set(cluster_labels))
    if n_unique_clusters < 2:
        # Datos sin varianza suficiente (ej. todas las features son NaN → imputed a igual valor)
        final_silhouette = 0.0
    else:
        final_silhouette = silhouette_score(X_scaled, cluster_labels)

    # 4. Isolation Forest
    iforest = IsolationForest(
        n_estimators=100,
        contamination=contamination,
        max_samples='auto',
        random_state=42,
    )
    iforest.fit(X_scaled)

    # Normalizar scores IF a [0,1] invertido: 1 = más anómalo
    raw_scores = iforest.decision_function(X_scaled)
    if_min = float(raw_scores.min())
    if_max = float(raw_scores.max())
    anomaly_scores_norm = 1.0 - ((raw_scores - if_min) / (if_max - if_min + 1e-8))

    # 5. Etiquetado de clústeres (Pista A: riesgo estructural)
    if target_series is not None:
        cluster_risk_labels = label_clusters_by_dropout(cluster_labels, target_series, optimal_k)
    else:
        cluster_risk_labels = {i: 'medium' for i in range(optimal_k)}

    # 6. Centroides en espacio original (para interpretabilidad)
    centroids_original = scaler.inverse_transform(kmeans.cluster_centers_)
    centroids_dict = {
        int(i): dict(zip(feature_names, [round(v, 4) for v in row]))
        for i, row in enumerate(centroids_original)
    }

    # 7. Distribución de estudiantes por clúster
    cluster_counts = {
        int(cid): int((cluster_labels == cid).sum())
        for cid in range(optimal_k)
    }

    # 8. Dropout rate real por clúster (para métricas)
    dropout_by_cluster = {}
    if target_series is not None:
        is_dropout = (target_series == 'Dropout').values
        for cid in range(optimal_k):
            mask = cluster_labels == cid
            dropout_by_cluster[int(cid)] = round(float(is_dropout[mask].mean()), 3)

    return {
        'imputer': imputer,
        'scaler': scaler,
        'kmeans': kmeans,
        'iforest': iforest,
        'n_clusters': optimal_k,
        'silhouette_score': round(float(final_silhouette), 4),
        'silhouette_by_k': sil_by_k,
        'cluster_labels': cluster_labels,
        'anomaly_scores': anomaly_scores_norm,
        'cluster_risk_labels': cluster_risk_labels,
        'centroids': centroids_dict,
        'cluster_counts': cluster_counts,
        'dropout_by_cluster': dropout_by_cluster,
        'feature_names': feature_names,
        'n_samples': len(features_df),
        'contamination': contamination,
        'if_score_min': if_min,
        'if_score_max': if_max,
    }


# ---------------------------------------------------------------------------
# Persistencia de artefactos
# ---------------------------------------------------------------------------

def save_layer_artifacts(artifacts: dict, layer_name: str, version: int, base_dir) -> str:
    """
    Guarda scaler, kmeans, iforest, imputer y metadata.json en disco.
    Retorna la ruta del directorio de artefactos.
    """
    import json

    artifacts_dir = Path(base_dir) / 'ml_artifacts' / layer_name / f'v{version}'
    artifacts_dir.mkdir(parents=True, exist_ok=True)

    joblib.dump(artifacts['scaler'],  artifacts_dir / 'scaler.pkl')
    joblib.dump(artifacts['kmeans'],  artifacts_dir / 'kmeans.pkl')
    joblib.dump(artifacts['iforest'], artifacts_dir / 'iforest.pkl')
    joblib.dump(artifacts['imputer'], artifacts_dir / 'imputer.pkl')

    metadata = {
        'layer_name': layer_name,
        'version': version,
        'feature_names': artifacts['feature_names'],
        'n_clusters': artifacts['n_clusters'],
        'silhouette_score': artifacts['silhouette_score'],
        'contamination': artifacts['contamination'],
        'n_samples': artifacts['n_samples'],
        'if_score_min': artifacts['if_score_min'],
        'if_score_max': artifacts['if_score_max'],
        'cluster_risk_labels': {str(k): v for k, v in artifacts['cluster_risk_labels'].items()},
    }
    (artifacts_dir / 'metadata.json').write_text(json.dumps(metadata, indent=2))

    return str(artifacts_dir)


def load_layer_artifacts(artifacts_dir: str) -> dict:
    """Carga los artefactos desde disco para scoring en producción."""
    import json

    base = Path(artifacts_dir)
    metadata = json.loads((base / 'metadata.json').read_text())
    return {
        'scaler':   joblib.load(base / 'scaler.pkl'),
        'kmeans':   joblib.load(base / 'kmeans.pkl'),
        'iforest':  joblib.load(base / 'iforest.pkl'),
        'imputer':  joblib.load(base / 'imputer.pkl'),
        'metadata': metadata,
    }
