"""
Carga el dataset UCI #697 - Predict Students' Dropout and Academic Success
y prepara las features para cada capa del sistema IRA.

Referencia: https://archive.ics.uci.edu/dataset/697/
"""

import io
import zipfile
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

DATA_DIR = Path(__file__).resolve().parent.parent.parent / 'ml_artifacts' / 'datasets'
UCI_URL = 'https://archive.ics.uci.edu/static/public/697/predict+students+dropout+and+academic+success.zip'
DATASET_FILE = DATA_DIR / 'uci_student_dropout.csv'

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

def download_dataset(force=False):
    """Descarga el dataset UCI si no existe localmente."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    if DATASET_FILE.exists() and not force:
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

    DATASET_FILE.write_bytes(content)
    print(f"Dataset guardado en: {DATASET_FILE}")


def load_uci_dataset():
    """Carga el dataset UCI. Descarga si no existe."""
    download_dataset()

    df = pd.read_csv(DATASET_FILE, sep=';')
    # Normalizar nombres de columnas (quitar tabs/espacios extras)
    df.columns = df.columns.str.strip()

    # Validar que el target existe
    if 'Target' not in df.columns:
        raise ValueError(f"Columna 'Target' no encontrada. Columnas: {list(df.columns)}")

    print(f"Dataset cargado: {len(df)} registros | "
          f"Dropout: {(df['Target'] == 'Dropout').sum()} | "
          f"Graduate: {(df['Target'] == 'Graduate').sum()} | "
          f"Enrolled: {(df['Target'] == 'Enrolled').sum()}")

    return df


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
        enrolled_1 = features['Curricular units 1st sem (enrolled)'].replace(0, np.nan)
        enrolled_2 = features['Curricular units 2nd sem (enrolled)'].replace(0, np.nan)
        features['approval_rate_1'] = (
            features['Curricular units 1st sem (approved)'] / enrolled_1
        )
        features['approval_rate_2'] = (
            features['Curricular units 2nd sem (approved)'] / enrolled_2
        )
        features['grade_trend'] = (
            features['Curricular units 2nd sem (grade)']
            - features['Curricular units 1st sem (grade)']
        )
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

    elif layer_name == 'engagement':
        enrolled_1 = features['Curricular units 1st sem (enrolled)'].replace(0, np.nan)
        enrolled_2 = features['Curricular units 2nd sem (enrolled)'].replace(0, np.nan)
        features['without_eval_rate_1'] = (
            features['Curricular units 1st sem (without evaluations)'] / enrolled_1
        )
        features['without_eval_rate_2'] = (
            features['Curricular units 2nd sem (without evaluations)'] / enrolled_2
        )
        features['eval_participation_rate'] = (
            features['Curricular units 2nd sem (evaluations)'] / enrolled_2
        )
        features = features.rename(columns={
            'Curricular units 1st sem (evaluations)': 'evaluations_sem1',
            'Curricular units 2nd sem (evaluations)': 'evaluations_sem2',
            'Curricular units 1st sem (without evaluations)': 'without_eval_sem1',
            'Curricular units 2nd sem (without evaluations)': 'without_eval_sem2',
            'Curricular units 1st sem (enrolled)': 'enrolled_sem1',
            'Curricular units 2nd sem (enrolled)': 'enrolled_sem2',
        })

    elif layer_name == 'financial':
        # Score de riesgo financiero compuesto
        features['financial_risk_score'] = (
            (1 - features['Tuition fees up to date'])
            + features['Debtor']
            - features['Scholarship holder'] * 0.5
        ).clip(lower=0)
        features = features.rename(columns={
            'Tuition fees up to date': 'tuition_current',
            'Scholarship holder': 'has_scholarship',
            'Debtor': 'is_debtor',
            "Mother's occupation": 'mother_occupation',
            "Father's occupation": 'father_occupation',
        })

    elif layer_name == 'enrollment':
        features['has_responsibilities'] = (
            (features['Marital status'] > 1).astype(int)
        )
        features = features.rename(columns={
            'Age at enrollment': 'age_enrollment',
            'Marital status': 'marital_status',
            'Displaced': 'displaced',
            'Application order': 'application_order',
            'International': 'international',
            'Educational special needs': 'special_needs',
        })

    return features.reset_index(drop=True)
