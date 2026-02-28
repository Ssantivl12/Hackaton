# Generated for IRA system — adds suggested_action and trigger_context to Alert

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('alerts', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='alert',
            name='suggested_action',
            field=models.TextField(
                blank=True,
                default='',
                help_text='Acción sugerida por el motor de decisiones al crear la alerta.',
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name='alert',
            name='trigger_context',
            field=models.JSONField(
                blank=True,
                default=dict,
                help_text='Contexto de trigger por capa: {"academic": "both", "engagement": "behavioral"}',
            ),
        ),
    ]
