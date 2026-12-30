"""
Statut « Intervenant terrain » (chantier « Permissions », phase 4, décision D4bis) : indépendant des droits, il
pilote le profil Technicien. Initialisé à partir du rôle : les comptes de rôle technicien deviennent intervenants
terrain, les autres non. Le retour arrière supprime la colonne.
"""

from django.db import migrations, models


def field_workers_from_role(apps, schema_editor):
    CustomUser = apps.get_model('accounts', 'CustomUser')
    CustomUser.objects.using(schema_editor.connection.alias).filter(role='technician').update(is_field_worker=True)


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0011_technicien_sans_types_intervention'),
    ]

    operations = [
        migrations.AddField(
            model_name='customuser',
            name='is_field_worker',
            field=models.BooleanField(default=False, help_text='Peut recevoir des interventions (profil Technicien).', verbose_name='Intervenant terrain'),
        ),
        migrations.RunPython(field_workers_from_role, migrations.RunPython.noop),
    ]
