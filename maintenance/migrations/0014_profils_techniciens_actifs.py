"""
Un profil Technicien n'est actif que pour un intervenant terrain en service (compte actif, non supprimé).
Les profils actifs qui ne respectent pas cette règle (activés à la main) sont désactivés, jamais supprimés :
les interventions passées gardent leur technicien. Retour : rien à restaurer.
"""

from django.db import migrations
from django.db.models import Q


def deactivate_profiles_without_field_worker(apps, schema_editor):
    Technician = apps.get_model('maintenance', 'Technician')
    Technician.objects.using(schema_editor.connection.alias).filter(is_active=True).filter(
        Q(user__is_field_worker=False) | Q(user__is_active=False) | Q(user__is_deleted=True)
    ).update(is_active=False)


class Migration(migrations.Migration):

    dependencies = [
        ('maintenance', '0013_technicien_intervenant_terrain'),
        ('accounts', '0014_suppression_role'),
    ]

    operations = [
        migrations.RunPython(deactivate_profiles_without_field_worker, migrations.RunPython.noop),
    ]
