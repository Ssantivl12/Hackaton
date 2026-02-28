# Generated for IRA system — adds TrainingRun and ModelEvaluation for continuous training

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('ml', '0001_initial'),
    ]

    operations = [
        migrations.CreateModel(
            name='TrainingRun',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True,
                                           serialize=False, verbose_name='ID')),
                ('trigger_source', models.CharField(
                    choices=[('manual', 'Manual'), ('scheduled', 'Programado'),
                              ('import', 'Importación de datos')],
                    default='manual', max_length=20,
                )),
                ('triggered_by', models.CharField(
                    blank=True, max_length=100,
                    help_text='Usuario o proceso que inició el reentrenamiento',
                )),
                ('status', models.CharField(
                    choices=[('running', 'En ejecución'), ('completed', 'Completado'),
                              ('failed', 'Fallido'), ('partial', 'Parcial (algunas capas fallaron)')],
                    default='running', max_length=20,
                )),
                ('started_at', models.DateTimeField(auto_now_add=True)),
                ('finished_at', models.DateTimeField(blank=True, null=True)),
                ('layers_attempted', models.JSONField(default=list)),
                ('layers_activated', models.JSONField(
                    default=list,
                    help_text='Capas donde el challenger superó al champion',
                )),
                ('layers_rejected', models.JSONField(
                    default=list,
                    help_text='Capas donde el champion se mantuvo activo',
                )),
                ('notes', models.TextField(blank=True)),
                ('error_detail', models.TextField(blank=True)),
            ],
            options={
                'verbose_name': 'Ejecución de Reentrenamiento',
                'verbose_name_plural': 'Ejecuciones de Reentrenamiento',
                'ordering': ['-started_at'],
            },
        ),
        migrations.CreateModel(
            name='ModelEvaluation',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True,
                                           serialize=False, verbose_name='ID')),
                ('training_run', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='evaluations', to='ml.trainingrun',
                )),
                ('challenger', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='evaluations_as_challenger', to='ml.layermodel',
                )),
                ('champion', models.ForeignKey(
                    blank=True, null=True,
                    on_delete=django.db.models.deletion.SET_NULL,
                    related_name='evaluations_as_champion', to='ml.layermodel',
                )),
                ('challenger_silhouette', models.FloatField()),
                ('challenger_n_clusters', models.IntegerField()),
                ('challenger_n_samples',  models.IntegerField()),
                ('champion_silhouette', models.FloatField(blank=True, null=True)),
                ('champion_n_clusters', models.IntegerField(blank=True, null=True)),
                ('champion_n_samples',  models.IntegerField(blank=True, null=True)),
                ('silhouette_delta', models.FloatField(blank=True, null=True)),
                ('outcome', models.CharField(
                    choices=[
                        ('activated',   'Activado (challenger superó al champion)'),
                        ('rejected',    'Rechazado (champion se mantuvo)'),
                        ('forced',      'Activado (forzado por usuario)'),
                        ('first_model', 'Activado (primer modelo de la capa)'),
                    ],
                    max_length=20,
                )),
                ('evaluated_at', models.DateTimeField(auto_now_add=True)),
                ('notes', models.TextField(blank=True)),
            ],
            options={
                'verbose_name': 'Evaluación de Modelo',
                'verbose_name_plural': 'Evaluaciones de Modelo',
                'ordering': ['-evaluated_at'],
            },
        ),
    ]
