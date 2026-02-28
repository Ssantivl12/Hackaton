"""
Carga el dataset de entrenamiento y prepara las features por capa.

Prioridad de carga:
  1) Dataset local personalizado en Excel/CSV (si existe)
  2) Dataset UCI #697 (fallback, se descarga automáticamente)
"""

import io
import zipfile
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

DATA_DIR = Path(__file__).resolve().parent.parent.parent / 'ml_artifacts' / 'datasets'
UCI_URL = 'https://archive.ics.uci.edu/static/public/697/predict+students+dropout+and+academic+success.zip'
UCI_DATASET_FILE = DATA_DIR / 'uci_student_dropout.csv'
CUSTOM_DATASET_FILE = DATA_DIR / 'Dataset_Entrenamiento_IRA.xlsx'

# ---------------------------------------------------------------------------
# Mapeo de columnas del template de docentes → columnas UCI equivalentes.
# Se aplica automáticamente cuando el dataset no tiene columnas UCI nativas.
# ---------------------------------------------------------------------------
TEACHER_TO_UCI_MAP: dict[str, str] = {
    # Académico
    'current_avg_grade':          'Curricular units 2nd sem (grade)',
    'semester_avg_grade':         'Curricular units 1st sem (grade)',
    'credits_enrolled':           'Curricular units 2nd sem (enrolled)',
    'credits_passed':             'Curricular units 2nd sem (approved)',
    # Engagement (proxies de tasa → conteo; el scaler normaliza diferencias de escala)
    'assignment_submission_rate': 'Curricular units 2nd sem (evaluations)',
    'attendance_rate_current':    'Curricular units 2nd sem (without evaluations)',
    'attendance_rate_previous':   'Curricular units 1st sem (evaluations)',
}

# ---------------------------------------------------------------------------
# Configuración de capas: qué columnas del UCI se usan y cómo se mapean
# ---------------------------------------------------------------------------
LAYER_CONFIG = {
    'academic': {
        'display_name': 'Rendimiento Académico',
        'weight': 0.35,
        'description': 'Notas, créditos aprobados/inscritos por semestre, tendencia y calificación previa',
        'uci_columns': [
            'Curricular units 1st sem (grade)',
            'Curricular units 2nd sem (grade)',
            'Curricular units 1st sem (enrolled)',
            'Curricular units 2nd sem (enrolled)',
            'Curricular units 1st sem (approved)',
            'Curricular units 2nd sem (approved)',
            'Previous qualification (grade)',
        ],
    },
    'engagement': {
        'display_name': 'Asistencia y Engagement',
        'weight': 0.25,
        'description': 'Participación en evaluaciones, unidades sin evaluación como proxy de desconexión',
        'uci_columns': [
            'Curricular units 1st sem (evaluations)',
            'Curricular units 2nd sem (evaluations)',
            'Curricular units 1st sem (without evaluations)',
            'Curricular units 2nd sem (without evaluations)',
            'Curricular units 1st sem (enrolled)',
            'Curricular units 2nd sem (enrolled)',
        ],
    },
    'financial': {
        'display_name': 'Situación Financiera y Socioeconómica',
        'weight': 0.25,
        'description': 'Estado de pago de matrícula, beca, deuda y ocupación de los padres',
        'uci_columns': [
            'Tuition fees up to date',
            'Scholarship holder',
            'Debtor',
            "Mother's occupation",
            "Father's occupation",
        ],
    },
    'enrollment': {
        'display_name': 'Comportamiento de Inscripción y Contexto',
        'weight': 0.15,
        'description': 'Edad de ingreso, estado civil, desplazamiento y orden de aplicación',
        'uci_columns': [
            'Age at enrollment',
            'Marital status',
            'Displaced',
            'Application order',
            'International',
            'Educational special needs',
        ],
    },
}


# ---------------------------------------------------------------------------
# Descarga y carga del dataset
# ---------------------------------------------------------------------------

def _safe_col(df: pd.DataFrame, col_name: str) -> pd.Series:
    """Retorna la columna si existe; de lo contrario una serie de NaN con el mismo índice."""
    if col_name in df.columns:
        return df[col_name].copy()
    return pd.Series(np.nan, index=df.index, dtype=float)


def _detect_dataset_format(df: pd.DataFrame) -> str:
    """
    Detecta si el dataset usa columnas UCI nativas o columnas del template de docentes.

    Returns:
        'uci'     - tiene al menos una columna UCI
        'custom'  - tiene columnas del template de docentes pero no UCI
        'unknown' - no reconocible
    """
    all_uci = {col for cfg in LAYER_CONFIG.values() for col in cfg['uci_columns']}
    if any(c in df.columns for c in all_uci):
        return 'uci'
    if any(c in df.columns for c in TEACHER_TO_UCI_MAP):
        return 'custom'
    return 'unknown'


def _apply_column_mapping(df: pd.DataFrame) -> pd.DataFrame:
    """
    Renombra columnas del template de docentes a sus equivalentes UCI
    cuando el dataset no tiene columnas UCI nativas.
    Columnas sin equivalente (financiero, matricula) quedan ausentes → KNNImputer las maneja.
    """
    fmt = _detect_dataset_format(df)
    if fmt == 'uci':
        return df

    if fmt == 'custom':
        rename_map = {k: v for k, v in TEACHER_TO_UCI_MAP.items() if k in df.columns}
        mapped = sorted(rename_map.keys())
        unmapped = [c for c in TEACHER_TO_UCI_MAP if c not in df.columns]
        print(
            f"  [INFO] Dataset personalizado detectado. "
            f"Columnas mapeadas: {mapped}. "
            f"Sin equivalente UCI (se imputarán): {unmapped}"
        )
        return df.rename(columns=rename_map)

    print(
        f"  [WARNING] Formato de dataset no reconocido. "
        f"Columnas disponibles: {list(df.columns[:12])}..."
    )
    return df


def download_dataset(force=False):
    """Descarga el dataset UCI si no existe localmente."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    if UCI_DATASET_FILE.exists() and not force:
        return

    print(f"Descargando dataset UCI desde:\n  {UCI_URL}")
    response = urllib.request.urlopen(UCI_URL, timeout=30)
    zip_bytes = response.read()

    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
        csv_names = [n for n in z.namelist() if n.endswith('.csv')]
        if not csv_names:
            raise FileNotFoundError("No se encontró archivo CSV dentro del ZIP del UCI.")
        with z.open(csv_names[0]) as f:
            content = f.read()

    UCI_DATASET_FILE.write_bytes(content)
    print(f"Dataset UCI guardado en: {UCI_DATASET_FILE}")


def _read_dataset_file(dataset_path: Path) -> pd.DataFrame:
    suffix = dataset_path.suffix.lower()

    if suffix in {'.xlsx', '.xls', '.xlsm'}:
        return pd.read_excel(dataset_path)

    if suffix == '.csv':
        # UCI usa ';'. Si el archivo no usa ese separador, fallback a autodetección.
        df = pd.read_csv(dataset_path, sep=';')
        if len(df.columns) == 1:
            df = pd.read_csv(dataset_path, sep=None, engine='python')
        return df

    raise ValueError(
        f"Formato no soportado para dataset: {dataset_path.name}. "
        "Usa .xlsx, .xls, .xlsm o .csv"
    )


def _normalize_target_column(df: pd.DataFrame) -> pd.DataFrame:
    target_col = next((c for c in df.columns if c.strip().lower() == 'target'), None)
    if target_col is None:
        raise ValueError(
            "Columna 'Target' no encontrada. "
            f"Columnas disponibles: {list(df.columns)}"
        )

    if target_col != 'Target':
        df = df.rename(columns={target_col: 'Target'})

    raw_target = df['Target'].astype(str).str.strip()
    lower_target = raw_target.str.lower()
    canonical = lower_target.map(
        {'dropout': 'Dropout', 'graduate': 'Graduate', 'enrolled': 'Enrolled'}
    )
    df['Target'] = canonical.fillna(raw_target)
    return df


def load_training_dataset(dataset_path: str | Path | None = None) -> pd.DataFrame:
    """
    Carga el dataset de entrenamiento.

    Si no se especifica dataset_path:
      - usa CUSTOM_DATASET_FILE si existe
      - caso contrario usa el dataset UCI (descargándolo si falta)
    """
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    if dataset_path is not None:
        source_path = Path(dataset_path)
    elif CUSTOM_DATASET_FILE.exists():
        source_path = CUSTOM_DATASET_FILE
    else:
        if not UCI_DATASET_FILE.exists():
            download_dataset()
        source_path = UCI_DATASET_FILE

    if not source_path.exists():
        raise FileNotFoundError(
            "Dataset no encontrado en "
            f"{source_path}. Coloca tu archivo en {CUSTOM_DATASET_FILE}"
        )

    df = _read_dataset_file(source_path)

    # Normalizar nombres de columnas (quitar tabs/espacios extras)
    df.columns = df.columns.astype(str).str.strip()
    df = _normalize_target_column(df)

    # Mapear columnas del template de docentes a nombres UCI si es necesario
    df = _apply_column_mapping(df)

    print(
        f"Dataset cargado desde: {source_path} | {len(df)} registros | "
        f"Dropout: {(df['Target'] == 'Dropout').sum()} | "
        f"Graduate: {(df['Target'] == 'Graduate').sum()} | "
        f"Enrolled: {(df['Target'] == 'Enrolled').sum()}"
    )
    return df


def load_uci_dataset():
    """
    Wrapper histórico para compatibilidad.
    Ahora carga el dataset local personalizado si existe; si no, usa UCI.
    """
    return load_training_dataset()


# ---------------------------------------------------------------------------
# Preparación de features por capa
# ---------------------------------------------------------------------------

def prepare_layer_features(df: pd.DataFrame, layer_name: str) -> pd.DataFrame:
    """
    Extrae y construye las features para una capa específica.
    Agrega features derivadas relevantes para cada capa.
    """
    config = LAYER_CONFIG[layer_name]
    available = [c for c in config['uci_columns'] if c in df.columns]
    missing = [c for c in config['uci_columns'] if c not in df.columns]
    if missing:
        print(f"  [WARNING] Columnas no encontradas en {layer_name}: {missing}")

    features = df[available].copy()

    if layer_name == 'academic':
        enrolled_1 = _safe_col(features, 'Curricular units 1st sem (enrolled)').replace(0, np.nan)
        enrolled_2 = _safe_col(features, 'Curricular units 2nd sem (enrolled)').replace(0, np.nan)
        approved_1 = _safe_col(features, 'Curricular units 1st sem (approved)')
        approved_2 = _safe_col(features, 'Curricular units 2nd sem (approved)')
        grade_1 = _safe_col(features, 'Curricular units 1st sem (grade)')
        grade_2 = _safe_col(features, 'Curricular units 2nd sem (grade)')
        features['approval_rate_1'] = approved_1 / enrolled_1
        features['approval_rate_2'] = approved_2 / enrolled_2
        features['grade_trend'] = grade_2 - grade_1
        # Renombrar para legibilidad
        features = features.rename(columns={
            'Curricular units 1st sem (grade)': 'grade_sem1',
            'Curricular units 2nd sem (grade)': 'grade_sem2',
            'Curricular units 1st sem (enrolled)': 'enrolled_sem1',
            'Curricular units 2nd sem (enrolled)': 'enrolled_sem2',
            'Curricular units 1st sem (approved)': 'approved_sem1',
            'Curricular units 2nd sem (approved)': 'approved_sem2',
            'Previous qualification (grade)': 'prev_grade',
        })
        # Garantizar que todas las columnas esperadas existen (NaN si faltan)
        for col in ['grade_sem1', 'grade_sem2', 'enrolled_sem1', 'enrolled_sem2',
                    'approved_sem1', 'approved_sem2', 'prev_grade']:
            if col not in features.columns:
                features[col] = np.nan

    elif layer_name == 'engagement':
        enrolled_1 = _safe_col(features, 'Curricular units 1st sem (enrolled)').replace(0, np.nan)
        enrolled_2 = _safe_col(features, 'Curricular units 2nd sem (enrolled)').replace(0, np.nan)
        without_1 = _safe_col(features, 'Curricular units 1st sem (without evaluations)')
        without_2 = _safe_col(features, 'Curricular units 2nd sem (without evaluations)')
        evals_2 = _safe_col(features, 'Curricular units 2nd sem (evaluations)')
        features['without_eval_rate_1'] = without_1 / enrolled_1
        features['without_eval_rate_2'] = without_2 / enrolled_2
        features['eval_participation_rate'] = evals_2 / enrolled_2
        features = features.rename(columns={
            'Curricular units 1st sem (evaluations)': 'evaluations_sem1',
            'Curricular units 2nd sem (evaluations)': 'evaluations_sem2',
            'Curricular units 1st sem (without evaluations)': 'without_eval_sem1',
            'Curricular units 2nd sem (without evaluations)': 'without_eval_sem2',
            'Curricular units 1st sem (enrolled)': 'enrolled_sem1',
            'Curricular units 2nd sem (enrolled)': 'enrolled_sem2',
        })
        for col in ['evaluations_sem1', 'evaluations_sem2', 'without_eval_sem1',
                    'without_eval_sem2', 'enrolled_sem1', 'enrolled_sem2']:
            if col not in features.columns:
                features[col] = np.nan

    elif layer_name == 'financial':
        tuition = _safe_col(features, 'Tuition fees up to date').fillna(1)
        debtor = _safe_col(features, 'Debtor').fillna(0)
        scholarship = _safe_col(features, 'Scholarship holder').fillna(0)
        features['financial_risk_score'] = (
            (1 - tuition) + debtor - scholarship * 0.5
        ).clip(lower=0)
        features = features.rename(columns={
            'Tuition fees up to date': 'tuition_current',
            'Scholarship holder': 'has_scholarship',
            'Debtor': 'is_debtor',
            "Mother's occupation": 'mother_occupation',
            "Father's occupation": 'father_occupation',
        })
        for col in ['tuition_current', 'has_scholarship', 'is_debtor',
                    'mother_occupation', 'father_occupation']:
            if col not in features.columns:
                features[col] = np.nan

    elif layer_name == 'enrollment':
        marital = _safe_col(features, 'Marital status').fillna(1)
        features['has_responsibilities'] = (marital > 1).astype(int)
        features = features.rename(columns={
            'Age at enrollment': 'age_enrollment',
            'Marital status': 'marital_status',
            'Displaced': 'displaced',
            'Application order': 'application_order',
            'International': 'international',
            'Educational special needs': 'special_needs',
        })
        for col in ['age_enrollment', 'marital_status', 'displaced',
                    'application_order', 'international', 'special_needs']:
            if col not in features.columns:
                features[col] = np.nan

    return features.reset_index(drop=True)
