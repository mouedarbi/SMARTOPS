"""
Suppression de la colonne `role` (chantier « Permissions », phase 11, décision F1 a).

Les droits viennent des groupes et des permissions ; le rôle fourni à l'application mobile est calculé à partir des
groupes (CustomUser.role, décision F2). Aucune donnée n'est à convertir à l'aller : la synchronisation P1 a placé
chaque compte dans le groupe de son rôle. Le retour arrière recrée la colonne et la remplit avec le même calcul
(Administrateur → admin, sinon Gestionnaire → manager, sinon technician).
"""

from django.db import migrations

GROUP_ROLES = (('Administrateur', 'admin'), ('Gestionnaire', 'manager'))


def fill_role_from_groups(apps, schema_editor):
    User = apps.get_model('accounts', 'CustomUser')
    using = schema_editor.connection.alias
    for user in User.objects.using(using).prefetch_related('groups'):
        names = {group.name for group in user.groups.all()}
        role = next((value for name, value in GROUP_ROLES if name in names), 'technician')
        User.objects.using(using).filter(pk=user.pk).update(role=role)


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0013_administrateur_lecture_droits'),
    ]

    operations = [
        # Au retour arrière, exécutée après la recréation de la colonne.
        migrations.RunPython(migrations.RunPython.noop, fill_role_from_groups),
        migrations.RemoveField(model_name='customuser', name='role'),
    ]
