"""Settlement, community, and fulfillment workflows."""
from decimal import Decimal
from uuid import UUID
from urllib.parse import urlparse
from django.contrib.auth.models import User
from django.core import signing
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from .models import (GiftCard,GiftRedemption,Referral,AffiliateCommission,Fulfillment,MarketplaceRequest,PostComment,WorkshopRoom,CreatorPost,AdminAudit,Order,Payment,Photo,CompetitionVote,Follow,OrderItem)
from .commerce import money,fill_paid_order
from .views import text_field,id_field,price_field,order_data,require_verified_email


def display(user):
    return getattr(getattr(user,'profile',None),'display_name',user.username)


def audit(user,action,target):
    AdminAudit.objects.create(actor=user,action=action,target=str(target))


def admin(user):
    if not user.is_staff:raise PermissionDenied('Administrator access required.')


def gift_data(g):
    return {'id':g.id,'order':g.order_id,'recipient':g.recipient,'amount':g.amount,'balance':g.balance,'active':g.activated,'code':str(g.code) if g.activated else None}


@api_view(['GET','POST'])
def gifts(request):
    if request.method=='POST':
        require_verified_email(request)
        from django.core.validators import validate_email
        from django.core.exceptions import ValidationError as DjangoValidationError
        email=text_field(request.data,'recipient',254).lower()
        try:validate_email(email)
        except DjangoValidationError:raise ValidationError('Enter a valid recipient email.')
        amount=price_field(request.data.get('amount'))
        if not Decimal('100')<=amount<=Decimal('10000'):raise ValidationError('Gift card amount must be INR 100–10,000.')
        with transaction.atomic():
            order=Order.objects.create(customer=request.user,total=amount,subtotal=amount)
            card=GiftCard.objects.create(order=order,recipient=email,amount=amount)
        return Response(gift_data(card),status=201)
    return Response([gift_data(g) for g in GiftCard.objects.filter(Q(order__customer=request.user)|Q(recipient__iexact=request.user.email,activated=True)).select_related('order').order_by('-id')])


@api_view(['POST'])
def redeem_gift(request):
    require_verified_email(request)
    try:code=UUID(str(request.data.get('code','')))
    except ValueError:raise ValidationError('Enter a valid gift card code.')
    with transaction.atomic():
        order=get_object_or_404(Order.objects.select_for_update(),pk=id_field(request.data,'order'),customer=request.user)
        if order.status=='paid':return Response(order_data(order))
        if order.status!='pending' or order.razorpay_order_id or not order.items.exists():raise ValidationError('This order cannot be paid with gift credit.')
        gift=get_object_or_404(GiftCard.objects.select_for_update(),code=code,recipient__iexact=request.user.email,activated=True)
        if gift.balance<order.total:raise ValidationError('Insufficient gift balance.')
        gift.balance-=order.total;gift.save(update_fields=['balance'])
        GiftRedemption.objects.create(gift=gift,order=order,amount=order.total)
        Payment.objects.create(order=order,amount=order.total,status='success',provider='gift')
        fill_paid_order(order)
    return Response(order_data(order))


@api_view(['GET','POST'])
def affiliates(request):
    if request.method=='POST':
        try:referrer_id=signing.loads(text_field(request.data,'code',500),salt='vbw-referral',max_age=365*86400)
        except signing.BadSignature:raise ValidationError('Invalid or expired referral code.')
        if referrer_id==request.user.id:raise ValidationError('Self referrals are unavailable.')
        with transaction.atomic():
            User.objects.select_for_update().get(pk=request.user.id)
            if Order.objects.filter(customer=request.user,status='paid').exists():raise ValidationError('Referral must be linked before the first purchase.')
            referrer=get_object_or_404(User,pk=referrer_id,is_active=True)
            referral,created=Referral.objects.get_or_create(customer=request.user,defaults={'referrer':referrer})
            if not created and referral.referrer_id!=referrer_id:raise ValidationError('A referral is already linked.')
    rows=AffiliateCommission.objects.filter(referral__referrer=request.user).select_related('order')
    if request.user.is_staff:rows=AffiliateCommission.objects.all().select_related('order','referral')
    return Response({'code':signing.dumps(request.user.pk,salt='vbw-referral'),'referred':Referral.objects.filter(referrer=request.user).count(),'linked':Referral.objects.filter(customer=request.user).exists(),'commissions':[{'id':c.id,'order':c.order_id,'amount':c.amount,'status':c.status} for c in rows.order_by('-id')]})


@api_view(['POST'])
def settle_affiliate(request,pk):
    admin(request.user)
    with transaction.atomic():
        c=get_object_or_404(AffiliateCommission.objects.select_for_update(),pk=pk)
        if c.status=='pending':
            c.status='settled';c.save(update_fields=['status']);audit(request.user,'affiliate settlement recorded',c.pk)
    return Response({'status':c.status})


def fulfillment_data(f):
    return {'id':f.id,'request':f.request_id,'type':f.request.kind,'details':f.request.details,'quote':f.quote,'address':f.address,'note':f.note,'tracking':f.tracking,'status':f.status,'order':f.order_id,'paid':bool(f.order and f.order.status=='paid')}


@api_view(['GET','POST'])
def fulfillment(request):
    if request.method=='POST':
        admin(request.user)
        with transaction.atomic():
            brief=get_object_or_404(MarketplaceRequest.objects.select_for_update(),pk=id_field(request.data,'request'),kind__in=['print','frame','contract','limited-edition'])
            if Fulfillment.objects.filter(request=brief).exists():raise ValidationError('Request already has a quote.')
            f=Fulfillment.objects.create(request=brief,quote=price_field(request.data.get('quote')),note=str(request.data.get('note',''))[:1000])
            brief.status='quoted';brief.save(update_fields=['status']);audit(request.user,'fulfillment quote',f.pk)
        return Response(fulfillment_data(f),status=201)
    rows=Fulfillment.objects.select_related('request','order')
    if not request.user.is_staff:rows=rows.filter(request__customer=request.user)
    return Response([fulfillment_data(f) for f in rows.order_by('-id')])


@api_view(['POST'])
def fulfillment_action(request,pk):
    with transaction.atomic():
        f=get_object_or_404(Fulfillment.objects.select_for_update(),pk=pk)
        action=request.data.get('action')
        if action=='accept':
            if f.request.customer_id!=request.user.pk:raise PermissionDenied()
            if f.status!='quoted':raise ValidationError('Quote has already been accepted.')
            if f.request.kind in ('print','frame'):f.address=text_field(request.data,'address',1000)
            f.order=Order.objects.create(customer=request.user,total=f.quote,subtotal=f.quote)
            f.status='awaiting_payment';f.save(update_fields=['order','address','status'])
        else:
            admin(request.user)
            if not f.order or f.order.status!='paid':raise ValidationError('Payment required before fulfillment.')
            allowed={'awaiting_payment':'processing','processing':'shipped','shipped':'delivered'}
            if allowed.get(f.status)!=action:raise ValidationError('Invalid fulfillment transition.')
            if action=='shipped':f.tracking=text_field(request.data,'tracking',160)
            f.status=action;f.save(update_fields=['status','tracking']);audit(request.user,'fulfillment '+action,f.pk)
        f.request.status=f.status;f.request.save(update_fields=['status'])
    return Response(fulfillment_data(f))


@api_view(['GET','POST'])
@permission_classes([AllowAny])
def comments(request,pk):
    post=get_object_or_404(CreatorPost,pk=pk)
    if request.method=='POST':
        if not request.user.is_authenticated:raise PermissionDenied()
        PostComment.objects.create(post=post,author=request.user,body=text_field(request.data,'body',2000))
    return Response([{'id':p.id,'author':display(p.author),'body':p.body,'date':p.created_at} for p in post.comments.select_related('author').order_by('id')[:200]])


@api_view(['GET','POST'])
def workshop(request,pk):
    post=get_object_or_404(CreatorPost,pk=pk,kind='workshop')
    if request.method=='POST':
        if post.author_id!=request.user.id:raise PermissionDenied()
        starts=parse_datetime(str(request.data.get('starts_at','')))
        url=text_field(request.data,'url',500)
        if not starts or timezone.is_naive(starts) or urlparse(url).scheme!='https' or not urlparse(url).netloc:raise ValidationError('Provide an ISO date/time with timezone and HTTPS meeting link.')
        room,_=WorkshopRoom.objects.update_or_create(post=post,defaults={'starts_at':starts,'join_url':url})
    else:
        if post.author_id!=request.user.id and not post.participants.filter(pk=request.user.id).exists():raise PermissionDenied('Join this workshop first.')
        room=get_object_or_404(WorkshopRoom,post=post)
    return Response({'starts_at':room.starts_at,'join_url':room.join_url})


@api_view(['GET'])
def achievements(request):
    user=request.user
    earned=[{'label':label,'count':count} for label,count in [('Published photographer',Photo.objects.filter(owner=user,status='approved').count()),('Community member',PostComment.objects.filter(author=user).count()),('Competition supporter',CompetitionVote.objects.filter(voter=user).count()),('Photo collector',OrderItem.objects.filter(order__customer=user,order__status='paid').count()),('Photographer follower',Follow.objects.filter(follower=user).count())] if count]
    return Response(earned)


@api_view(['GET'])
def audit_log(request):
    admin(request.user)
    return Response([{'actor':display(a.actor) if a.actor else 'Deleted user','action':a.action,'target':a.target,'date':a.created_at} for a in AdminAudit.objects.select_related('actor').order_by('-id')[:200]])


