from decimal import Decimal, ROUND_HALF_UP
from django.utils import timezone
from django.db import transaction
from django.core.mail import send_mail
from django.conf import settings
from rest_framework.exceptions import ValidationError
from .models import Coupon, License, Payout, OrderItem

CENT=Decimal('0.01')
LICENSES={
    'standard':('Standard digital',Decimal('1.00'),'Non-exclusive digital use in personal or commercial projects. Redistribution or resale of the original is prohibited.'),
    'personal':('Personal',Decimal('0.80'),'Non-exclusive, non-commercial personal use. Redistribution, resale and commercial use are prohibited.'),
    'commercial':('Commercial',Decimal('1.50'),'Non-exclusive commercial use in marketing and client projects. Standalone redistribution and resale are prohibited.'),
    'extended':('Extended',Decimal('3.00'),'Non-exclusive extended use including merchandise featuring the image in a larger design. Resale of the standalone original is prohibited.'),
    'enterprise':('Enterprise',Decimal('5.00'),'Non-exclusive enterprise-wide use by one organization and authorized employees in publications, campaigns and internal projects. Standalone resale and transfer to unrelated organizations are prohibited.'),
}
FEE_RATE=Decimal('.15')

def money(value): return value.quantize(CENT,rounding=ROUND_HALF_UP)

def license_option(photo,kind):
    if kind not in LICENSES: raise ValidationError({'license_kind':'Choose a valid license.'})
    label,rate,terms=LICENSES[kind]
    if kind=='standard':terms=photo.license_terms
    return {'kind':kind,'label':label,'price':money(photo.price*rate),'terms':terms}

def coupon_for(code):
    code=str(code or '').strip().upper()
    if not code:return None
    coupon=Coupon.objects.filter(code=code,active=True).first()
    if not coupon or (coupon.expires_at and coupon.expires_at<=timezone.now()):raise ValidationError({'coupon':'This discount code is invalid or expired.'})
    return coupon

def fill_paid_order(order):
    if order.status=='paid':return
    order.status='paid';order.save(update_fields=['status'])
    for item in order.items.all():License.objects.get_or_create(item=item)
    from .models import GiftCard, Referral, AffiliateCommission
    gift=GiftCard.objects.filter(order=order).first()
    if gift and not gift.activated:
        gift.activated=True;gift.balance=gift.amount;gift.save(update_fields=['activated','balance'])
        transaction.on_commit(lambda:send_mail('View By World gift card',f'Your gift card code is {gift.code}. Redeem it at {settings.PUBLIC_APP_URL}/#extras/gifts.',settings.DEFAULT_FROM_EMAIL,[gift.recipient],fail_silently=True))
    referral=Referral.objects.filter(customer=order.customer).first()
    fees=sum((item.fee_snapshot for item in order.items.all()),Decimal('0'))
    if referral and fees>0:
        commission=money(min(fees,order.total*Decimal('.05')))
        if commission>0:AffiliateCommission.objects.get_or_create(order=order,defaults={'referral':referral,'amount':commission})
    transaction.on_commit(lambda:send_mail('View By World purchase confirmed',f'Order #{order.id} is confirmed. Your licenses are ready at {settings.PUBLIC_APP_URL}/#licenses.',settings.DEFAULT_FROM_EMAIL,[order.customer.email],fail_silently=True))

def creator_balance(user):
    items=OrderItem.objects.filter(photo__owner=user,order__status='paid')
    gross=sum((i.price_snapshot for i in items),Decimal('0'))
    discounts=sum((i.discount_snapshot for i in items),Decimal('0'))
    fees=sum((i.fee_snapshot for i in items),Decimal('0'))
    net=gross-discounts-fees
    payouts=Payout.objects.filter(photographer=user)
    reserved=sum((p.amount for p in payouts.exclude(status='rejected')),Decimal('0'))
    return {'gross':gross,'discounts':discounts,'commission':fees,'net':net,'available':max(Decimal('0'),net-reserved)}

