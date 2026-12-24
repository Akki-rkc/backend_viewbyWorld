from django.db import migrations,models

def backfill(apps,schema_editor):
    Order=apps.get_model('market','Order')
    Profile=apps.get_model('market','Profile')
    Coupon=apps.get_model('market','Coupon')
    Order.objects.filter(subtotal=0).update(subtotal=models.F('total'))
    Profile.objects.filter(user__username__in=['creator@example.test','creator2@example.test','buyer@example.test','admin@example.test']).update(email_verified=True)
    Coupon.objects.get_or_create(code='WELCOME10',defaults={'percent':10})

class Migration(migrations.Migration):
    dependencies=[('market','0002_cartitem_license_kind_order_coupon_code_and_more')]
    operations=[migrations.RunPython(backfill,migrations.RunPython.noop)]
