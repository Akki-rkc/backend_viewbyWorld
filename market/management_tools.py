import csv
from datetime import timedelta
from io import StringIO
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.decorators import api_view
from rest_framework.response import Response
from rest_framework.exceptions import ValidationError
from .models import Profile,RiskEvent,Order,Payment,Photo,Report

@api_view(['POST'])
def request_verification(request):
    from .views import require_role,text_field
    require_role(request,'photographer');p=get_object_or_404(Profile,user=request.user)
    if p.verification_status=='verified':raise ValidationError({'detail':'Creator profile has already been reviewed.'})
    p.verification_status='pending';p.verification_note=text_field(request.data,'note',1500);p.save(update_fields=['verification_status','verification_note'])
    return Response({'detail':'Creator profile review requested.'})

@api_view(['GET'])
def verification_queue(request):
    from .views import require_role
    require_role(request,'admin')
    return Response([{'id':p.user_id,'name':p.display_name,'status':p.verification_status,'note':p.verification_note} for p in Profile.objects.filter(role='photographer').exclude(verification_status='unverified')])

@api_view(['POST'])
def verification_decision(request,pk):
    from .views import require_role,text_field
    require_role(request,'admin');p=get_object_or_404(Profile,user_id=pk,role='photographer',verification_status='pending')
    decision=request.data.get('decision')
    if decision not in ('verified','rejected'):raise ValidationError({'decision':'Invalid review decision.'})
    p.verification_status=decision;p.verification_note=text_field(request.data,'note',1500);p.save(update_fields=['verification_status','verification_note']);return Response(status=204)

def flag_risk(user,order,reason,severity='medium'):
    RiskEvent.objects.get_or_create(user=user,order=order,reason=reason,resolved=False,defaults={'severity':severity})

def flag_failed_attempts(order):
    cutoff=timezone.now()-timedelta(minutes=15)
    if Payment.objects.filter(order=order,status='failed',created_at__gte=cutoff).count()>=3:flag_risk(order.customer,order,'Three or more failed payment attempts in 15 minutes')

@api_view(['GET'])
def risk_queue(request):
    from .views import require_role
    require_role(request,'admin')
    return Response([{'id':r.pk,'user_id':r.user_id,'order_id':r.order_id,'reason':r.reason,'severity':r.severity,'resolved':r.resolved,'note':r.note,'date':r.created_at} for r in RiskEvent.objects.order_by('-created_at')[:200]])

@api_view(['POST'])
def resolve_risk(request,pk):
    from .views import require_role,text_field
    require_role(request,'admin');r=get_object_or_404(RiskEvent,pk=pk,resolved=False);r.resolved=True;r.note=text_field(request.data,'note',1000);r.save(update_fields=['resolved','note']);return Response(status=204)

def sales_csv(days):
    start=timezone.localdate()-timedelta(days=days-1)
    output=StringIO();writer=csv.writer(output);writer.writerow(['Order ID','Created','Status','Currency','Subtotal','Discount','Total','Payment provider','Commission'])
    for order in Order.objects.filter(created_at__date__gte=start).prefetch_related('items','payments').order_by('created_at'):
        provider=next((p.provider for p in order.payments.all() if p.status=='success'),'')
        commission=sum((i.fee_snapshot for i in order.items.all()),0) if order.status=='paid' else 0
        writer.writerow([order.pk,order.created_at.isoformat(),order.status,order.currency,order.subtotal,order.discount,order.total,provider,commission])
    return output.getvalue()

@api_view(['GET'])
def sales_report(request):
    from .views import require_role
    require_role(request,'admin')
    days=request.query_params.get('days','30')
    if days not in ('7','30','90','365'):raise ValidationError({'days':'Choose 7, 30, 90, or 365 days.'})
    response=HttpResponse(sales_csv(int(days)),content_type='text/csv; charset=utf-8');response['Content-Disposition']=f'attachment; filename="viewbyworld-sales-{days}d.csv"';return response

@api_view(['GET'])
def duplicate_queue(request):
    from .views import require_role
    require_role(request,'admin')
    rows=[]
    for p in Photo.objects.exclude(duplicate_info=[]).select_related('owner').order_by('-created_at'):
        matches=[]
        for m in p.duplicate_info:
            target=Photo.objects.filter(pk=m.get('photo_id')).first()
            if target:matches.append(dict(m,title=target.title,preview=f'/api/photos/{target.pk}/preview',status=target.status))
        if matches:rows.append({'id':p.pk,'title':p.title,'status':p.status,'preview':f'/api/photos/{p.pk}/preview','matches':matches,'quality':p.quality_metrics})
    return Response(rows)

@api_view(['GET'])
def copyright_cases(request):
    from .views import require_role
    require_role(request,'photographer')
    return Response([{'id':r.id,'photo':r.photo.title,'reason':r.reason,'status':'resolved' if r.resolved else r.review_status,'response':r.creator_response,'investigation_note':r.investigation_note,'resolution':r.resolution} for r in Report.objects.filter(photo__owner=request.user,kind='copyright').select_related('photo')])

@api_view(['POST'])
def copyright_respond(request,pk):
    from .views import text_field,require_role
    require_role(request,'photographer');r=get_object_or_404(Report,pk=pk,photo__owner=request.user,kind='copyright',resolved=False)
    r.creator_response=text_field(request.data,'message',2500);r.save(update_fields=['creator_response']);return Response(status=204)

@api_view(['POST'])
def investigate_report(request,pk):
    from .views import text_field,require_role
    require_role(request,'admin');r=get_object_or_404(Report,pk=pk,resolved=False);r.review_status='investigating';r.investigation_note=text_field(request.data,'note',2000);r.save(update_fields=['review_status','investigation_note']);return Response(status=204)
