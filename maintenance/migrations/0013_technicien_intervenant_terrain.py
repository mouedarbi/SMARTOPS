"""Le profil Technicien se rattache à un intervenant terrain (is_field_worker), plus à un rôle (phase 4)."""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('maintenance', '0012_permissions_metier'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('accounts', '0012_intervenant_terrain'),
    ]

    operations = [
        migrations.AlterField(
            model_name='technician',
            name='user',
            field=models.OneToOneField(limit_choices_to={'is_field_worker': True}, on_delete=django.db.models.deletion.CASCADE, related_name='technician_profile', to=settings.AUTH_USER_MODEL, verbose_name='Utilisateur'),
        ),
    ]
