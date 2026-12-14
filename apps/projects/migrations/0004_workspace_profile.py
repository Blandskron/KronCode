from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('projects', '0003_workspace_layout'),
    ]

    operations = [
        migrations.AddField(
            model_name='workspace',
            name='profile',
            field=models.JSONField(blank=True, default=dict, editable=False, verbose_name='Perfil del workspace'),
        ),
    ]
