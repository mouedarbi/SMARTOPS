"""
L'application « chantiers » a quitté le Core : elle devient le module premium Chantiers et le module
Protection incendie passive. Ses anciennes tables sont supprimées, seulement si elles sont toutes
vides (aucune donnée n'est jamais perdue), avec leur historique de migration, pour que le module
reparte de sa propre migration initiale.
"""

from django.db import migrations

OLD_TABLES = (
    'chantiers_position', 'chantiers_zone', 'chantiers_standardtext', 'chantiers_systemdocument',
    'chantiers_firestopsystem', 'chantiers_chantierdocument', 'chantiers_chantier',
)


def drop_old_tables(apps, schema_editor):
    connection = schema_editor.connection
    existing = [name for name in OLD_TABLES if name in connection.introspection.table_names()]
    if not existing:
        return
    quote = connection.ops.quote_name
    with connection.cursor() as cursor:
        for name in existing:
            cursor.execute(f"SELECT COUNT(*) FROM {quote(name)}")
            if cursor.fetchone()[0]:
                return  # Des données existent : on ne touche à rien.
        for name in existing:  # Ordre : les tables qui référencent les autres d'abord.
            cursor.execute(f"DROP TABLE {quote(name)}")
        cursor.execute("DELETE FROM django_migrations WHERE app = %s", ['chantiers'])


class Migration(migrations.Migration):

    dependencies = [
        ('maintenance', '0009_ticket_lieu'),
    ]

    operations = [
        migrations.RunPython(drop_old_tables, migrations.RunPython.noop),
    ]
