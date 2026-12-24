"""Razorpay test checkout. Provider secrets never leave the backend."""
import base64, hashlib, hmac, json
from urllib.request import Request, urlopen
from urllib.error import URLError
from uuid import uuid5, NAMESPACE_URL
from django.conf import settings
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.csrf import csrf_exempt
from rest_framework.decorators import api_view
from rest_framework.response import Response
from rest_framework.exceptions import ValidationError, APIException
from .models import Order, Payment
from .commerce import fill_paid_order

def configured(): return bool((settings.RAZORPAY_KEY_ID.startswith('rzp_test_') or (settings.RAZORPAY_LIVE_ENABLED and settings.RAZORPAY_KEY_ID.startswith('rzp_live_'))) and settings.RAZORPAY_KEY_SECRET)

def provider_request(path,body=None):
    if not configured():raise ValidationError({'detail':'Configure Razorpay credentials on the server.'})
    auth=base64.b64encode(f'{settings.RAZORPAY_KEY_ID}:{settings.RAZORPAY_KEY_SECRET}'.encode()).decode()
    req=Request('https://api.razorpay.com/v1/'+path,data=json.dumps(body).encode() if body is not None else None,headers={'Authorization':'Basic '+auth,'Content-Type':'application/json'})
    try:
        with urlopen(req,timeout=20) as response:return json.load(response)
    except (URLError,TimeoutError,ValueError):raise APIException('Razorpay is temporarily unavailable. Please retry.')

@api_view(['GET'])
def payment_options(request):return Response({'razorpay':configured(),'razorpay_live':configured() and settings.RAZORPAY_KEY_ID.startswith('rzp_live_'),'simulator':settings.ALLOW_SIMULATED_PAYMENTS})

@api_view(['POST'])
def razorpay_order(request,pk):
    with transaction.atomic():
        order=get_object_or_404(Order.objects.select_for_update(),pk=pk,customer=request.user,status='pending')
        amount=int(order.total*100)
        if amount<100:raise ValidationError({'detail':'Razorpay requires at least INR 1.'})
        if not configured():raise ValidationError({'detail':'Razorpay keys are not configured.'})
        if not order.razorpay_order_id:
            result=provider_request('orders',{'amount':amount,'currency':order.currency,'receipt':f'vbw-{order.pk}'})
            order.razorpay_order_id=result['id'];order.save(update_fields=['razorpay_order_id'])
    return Response({'key':settings.RAZORPAY_KEY_ID,'order_id':order.razorpay_order_id,'amount':amount,'currency':order.currency,'email':request.user.email,'local_order_id':order.pk})

def complete_provider_payment(order,details):
    pid=details.get('id','')
    if not order.razorpay_order_id or not pid.startswith('pay_') or details.get('order_id')!=order.razorpay_order_id or details.get('status')!='captured' or details.get('amount')!=int(order.total*100) or details.get('currency')!=order.currency:
        raise ValidationError({'detail':'Payment is not yet captured or does not match this order.'})
    if order.status=='paid':return
    if order.status!='pending':raise ValidationError({'detail':'This order cannot be paid.'})
    existing=Payment.objects.filter(provider_ref=pid).first()
    if existing and existing.order_id!=order.id:raise ValidationError({'detail':'Payment already belongs to another order.'})
    Payment.objects.get_or_create(provider_ref=pid,defaults={'order':order,'event_ref':uuid5(NAMESPACE_URL,'razorpay:'+pid),'amount':order.total,'status':'success','provider':'razorpay'})
    fill_paid_order(order)

@api_view(['POST'])
def razorpay_verify(request,pk):
    from .views import order_data
    from .management_tools import flag_risk
    if not configured():raise ValidationError({'detail':'Razorpay unavailable.'})
    pid=str(request.data.get('razorpay_payment_id',''))
    signature=str(request.data.get('razorpay_signature',''))
    if not pid.startswith('pay_') or not pid[4:].isalnum():raise ValidationError({'detail':'Invalid payment reference.'})
    try:
        with transaction.atomic():
            order=get_object_or_404(Order.objects.select_for_update(),pk=pk,customer=request.user)
            expected=hmac.new(settings.RAZORPAY_KEY_SECRET.encode(),f'{order.razorpay_order_id}|{pid}'.encode(),hashlib.sha256).hexdigest()
            if not order.razorpay_order_id or not hmac.compare_digest(expected,signature):raise ValidationError({'detail':'Payment signature did not match.'})
            details=provider_request('payments/'+pid)
            complete_provider_payment(order,details)
    except ValidationError:
        flag_risk(request.user,Order.objects.filter(pk=pk,customer=request.user).first(),'Razorpay payment verification rejected','medium')
        raise
    return Response(order_data(order))

@csrf_exempt
def razorpay_webhook(request):
    if request.method!='POST':return JsonResponse({'detail':'Method not allowed'},status=405)
    secret=settings.RAZORPAY_WEBHOOK_SECRET
    if not secret or not configured():return JsonResponse({'detail':'Not configured'},status=403)
    signature=request.headers.get('X-Razorpay-Signature','')
    expected=hmac.new(secret.encode(),request.body,hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected,signature):return JsonResponse({'detail':'Invalid signature'},status=403)
    try:
        event=json.loads(request.body)
        if event.get('event')=='payment.captured':
            payment=event['payload']['payment']['entity']
            with transaction.atomic():
                order=Order.objects.select_for_update().filter(razorpay_order_id=payment.get('order_id')).first()
                if order:complete_provider_payment(order,payment)
    except (ValueError, KeyError,TypeError,ValidationError):return JsonResponse({'detail':'Invalid payment event'},status=400)
    return JsonResponse({'received':True})


