"""
Lieu enregistré sur le ticket (obligatoire), équipement facultatif.
Les tickets existants reçoivent le lieu de leur équipement.
"""

import django.db.models.deletion
from django.db import migrations, models


def fill_building(apps, schema_editor):
    MaintenanceTicket = apps.get_model('maintenance', 'MaintenanceTicket')
    for ticket in MaintenanceTicket.objects.select_related('equipment').only('pk', 'equipment__building_id').iterator():
        MaintenanceTicket.objects.filter(pk=ticket.pk).update(building_id=ticket.equipment.building_id)


class Migration(migrations.Migration):

    dependencies = [
        ('inventory', '0007_archivage'),
        ('maintenance', '0008_ticket_equipe'),
    ]

    operations = [
        migrations.AddField(
            model_name='maintenanceticket',
            name='building',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT,
                                    related_name='maintenance_tickets', to='inventory.building', verbose_name='Lieu'),
        ),
        migrations.RunPython(fill_building, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='maintenanceticket',
            name='building',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,
                                    related_name='maintenance_tickets', to='inventory.building', verbose_name='Lieu'),
        ),
        migrations.AlterField(
            model_name='maintenanceticket',
            name='equipment',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                                    related_name='maintenance_tickets', to='inventory.equipment',
                                    verbose_name='Équipement'),
        ),
    ]
