from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from urllib.parse import quote
from django.core import signing
from django.contrib.auth.models import User
from django.views.decorators.cache import cache_page
from django.db import transaction
from django.db.models import Avg,Sum,Count,Q,OuterRef,Subquery
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.decorators import api_view,permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied,ValidationError
from .models import Photo,Profile,Wishlist,Review,License,Order,OrderItem,Payment,Payout,Report,DownloadLog
from .commerce import creator_balance, coupon_for, money
from .ai import similar_photos

@api_view(['GET'])
@permission_classes([AllowAny])
def portfolio(request,pk):
    from .views import photo_data,photo_query_stats
    from .community import collection_data,service_data
    p=get_object_or_404(Profile,user_id=pk,role='photographer',user__is_active=True)
    photos=photo_query_stats(Photo.objects.filter(owner=p.user,status='approved'))
    cover=p.cover_photo if p.cover_photo and p.cover_photo.status=='approved' else photos.first()
    return Response({'id':p.user_id,'name':p.display_name,'bio':p.bio,'location':p.location,'website':p.website,'photos':[photo_data(x) for x in photos],'sales':OrderItem.objects.filter(photo__owner=p.user,order__status='paid').count(),'ratings':Review.objects.filter(photo__owner=p.user).aggregate(avg=Avg('rating'),count=Count('id')),'story':p.story,'cover':f'/api/photos/{cover.pk}/preview' if cover else None,'followers':p.user.creator_followers.count(),'verified':p.verification_status=='verified','collections':[collection_data(c) for c in p.user.collections.filter(public=True)],'services':[service_data(s) for s in p.user.photography_services.filter(active=True)]})

@cache_page(30)
@api_view(['GET'])
@permission_classes([AllowAny])
def creators(request):
    approved=Photo.objects.filter(owner_id=OuterRef('user_id'),status='approved').order_by('-created_at')
    profiles=Profile.objects.filter(role='photographer',user__is_active=True).only(
        'user_id','display_name','bio','location'
    ).annotate(
        photo_count=Count('user__photos',filter=Q(user__photos__status='approved')),
        latest_approved_photo_id=Subquery(approved.values('pk')[:1]),
    ).order_by('display_name')
    return Response([{'id':p.user_id,'name':p.display_name,'bio':p.bio,'location':p.location,'photos':p.photo_count,'cover':f'/api/photos/{p.latest_approved_photo_id}/preview' if p.latest_approved_photo_id else None} for p in profiles])

@api_view(['GET','POST'])
def wishlist(request):
    from .views import photo_data,photo_query_stats,id_field
    if request.method=='POST':
        p=get_object_or_404(Photo,status='approved',pk=id_field(request.data,'photo_id'))
        Wishlist.objects.get_or_create(user=request.user,photo=p)
    photos=photo_query_stats(Photo.objects.filter(wishlist__user=request.user,status='approved'))
    return Response([photo_data(p) for p in photos])

@api_view(['DELETE'])
def wishlist_remove(request,pk):
    Wishlist.objects.filter(user=request.user,photo_id=pk).delete();return Response(status=204)

@api_view(['GET','POST'])
@permission_classes([AllowAny])
def reviews(request,pk):
    p=get_object_or_404(Photo,status='approved',pk=pk)
    if request.method=='POST':
        if not request.user.is_authenticated or not License.objects.filter(item__photo=p,item__order__customer=request.user,item__order__status='paid',active=True).exists():raise PermissionDenied('Only verified purchasers may review a photograph.')
        try:rating=int(str(request.data.get('rating','')))
        except ValueError:raise ValidationError({'rating':'Use an integer from 1 to 5.'})
        if not 1<=rating<=5:raise ValidationError({'rating':'Use an integer from 1 to 5.'})
        Review.objects.update_or_create(user=request.user,photo=p,defaults={'rating':rating,'comment':str(request.data.get('comment',''))[:1000]})
        from .views import invalidate_photo_catalog_cache
        invalidate_photo_catalog_cache()
    return Response([{'id':r.id,'name':getattr(getattr(r.user,'profile',None),'display_name','Verified buyer'),'rating':r.rating,'comment':r.comment,'created_at':r.created_at} for r in p.reviews.select_related('user').order_by('-created_at')])

@api_view(['GET'])
@permission_classes([AllowAny])
def similar(request,pk):
    from .views import photo_data,photo_query_stats
    p=get_object_or_404(Photo,pk=pk,status='approved')
    candidates=photo_query_stats(Photo.objects.filter(status='approved').exclude(pk=pk))
    return Response([photo_data(x) for x in similar_photos(p,candidates)[:8]])

@api_view(['POST'])
def apply_coupon(request):
    c=coupon_for(request.data.get('code'))
    if not c:raise ValidationError({'coupon':'Enter a coupon code.'})
    return Response({'code':c.code,'percent':c.percent})

@api_view(['GET'])
def signed_download(request,pk):
    l=get_object_or_404(License,pk=pk,active=True,item__order__customer=request.user,item__order__status='paid')
    token=signing.dumps({'license':l.pk,'user':request.user.pk},salt='vbw.download')
    return Response({'url':f'/api/licenses/{l.pk}/download?token={quote(token,safe="")}','expires_in':300})

@api_view(['GET'])
def invoice(request,pk):
    from reportlab.pdfgen import canvas
    from reportlab.lib.pagesizes import A4
    order=get_object_or_404(Order,pk=pk,customer=request.user,status='paid')
    b=BytesIO();c=canvas.Canvas(b,pagesize=A4)
    def heading():
        c.setFillColorRGB(.12,.28,.22);c.rect(0,740,595,102,fill=1,stroke=0)
        c.setFillColorRGB(1,1,1);c.setFont('Helvetica-Bold',25);c.drawString(40,795,'VIEW BY WORLD');c.setFont('Helvetica',12);c.drawString(40,770,f'Purchase invoice / receipt #{order.id}')
        c.setFillColorRGB(.1,.15,.12)
    heading();y=705;c.setFont('Helvetica',11);c.drawString(40,y,f'Account: {order.customer.email}');y-=24;c.drawString(40,y,f'Date: {order.created_at:%Y-%m-%d}   Currency: {order.currency}');y-=35
    for item in order.items.all():
        if y<130:c.showPage();heading();y=700
        c.setFont('Helvetica-Bold',11);c.drawString(40,y,item.title_snapshot[:63]);c.drawRightString(555,y,f'INR {item.price_snapshot}');y-=16
        c.setFont('Helvetica',10);c.drawString(40,y,f'{item.license_kind.title()} license');y-=30
    c.setFont('Helvetica',11);c.drawString(40,y,f'Discount: INR {order.discount}');y-=28;c.setFont('Helvetica-Bold',14);c.drawString(40,y,'Total');c.drawRightString(555,y,f'INR {order.total}');y-=45
    c.setFont('Helvetica',10);c.drawString(40,y,'Academic prototype receipt. Test transactions only; no tax invoice or actual GST charged.')
    c.save();b.seek(0);return FileResponse(b,as_attachment=True,filename=f'viewbyworld-invoice-{order.id}.pdf',content_type='application/pdf')

@api_view(['GET','POST'])
def payouts(request):
    from .views import require_role,price_field,require_verified_email
    require_role(request,'photographer')
    if request.method=='POST':
        require_verified_email(request)
        amount=price_field(request.data.get('amount'))
        with transaction.atomic():
            User.objects.select_for_update().get(pk=request.user.pk)
            if amount>creator_balance(request.user)['available']:raise ValidationError({'amount':'Amount exceeds available earnings.'})
            Payout.objects.create(photographer=request.user,amount=amount)
    return Response({'balance':{k:str(v) for k,v in creator_balance(request.user).items()},'requests':[{'id':p.pk,'amount':str(p.amount),'status':p.status,'note':p.note,'date':p.created_at} for p in Payout.objects.filter(photographer=request.user).order_by('-created_at')]})

@api_view(['POST'])
def payout_review(request,pk):
    from .views import require_role
    require_role(request,'admin')
    decision=request.data.get('decision')
    if decision not in ('paid','rejected'):raise ValidationError({'decision':'Invalid decision.'})
    with transaction.atomic():
        p=get_object_or_404(Payout.objects.select_for_update(),pk=pk,status='pending')
        p.status=decision;p.note=str(request.data.get('note','Simulated admin payout decision.'))[:1000];p.save()
    return Response({'detail':'Payout decision saved (simulated; no bank transfer). '})

@api_view(['GET'])
def analytics(request):
    from .views import require_role
    require_role(request,'admin')
    days=request.query_params.get('days','30')
    if days not in ('7','30','90','365'):raise ValidationError({'days':'Choose 7, 30, 90 or 365 days.'})
    start=timezone.localdate()-timedelta(days=int(days)-1)
    orders=Order.objects.filter(created_at__date__gte=start)
    paid=orders.filter(status='paid');items=OrderItem.objects.filter(order__in=paid).select_related('photo','photo__category','photo__owner','photo__owner__profile','order')
    series=defaultdict(lambda:Decimal('0'));categories=defaultdict(lambda:Decimal('0'));creators=defaultdict(lambda:Decimal('0'));fee=Decimal('0')
    for order in paid:series[timezone.localtime(order.created_at).date().isoformat()]+=order.total
    for item in items:
        net=item.price_snapshot-item.discount_snapshot;categories[item.photo.category.name]+=net
        name=getattr(getattr(item.photo.owner,'profile',None),'display_name','Creator');creators[name]+=net-item.fee_snapshot;fee+=item.fee_snapshot
    dates=[(start+timedelta(days=i)).isoformat() for i in range(int(days))]
    return Response({'days':int(days),'revenue':str(paid.aggregate(total=Sum('total'))['total'] or 0),'commission':str(fee),'orders':orders.count(),'paid':paid.count(),'downloads':DownloadLog.objects.filter(created_at__date__gte=start).count(),'pending_reviews':Photo.objects.filter(status='pending').count(),'open_reports':Report.objects.filter(resolved=False).count(),'users':User.objects.count(),'series':[{'label':d,'value':str(series[d])} for d in dates],'categories':[{'label':k,'value':str(v)} for k,v in sorted(categories.items(),key=lambda x:-x[1])],'creators':[{'label':k,'value':str(v)} for k,v in sorted(creators.items(),key=lambda x:-x[1])[:10]],'payouts':[{'id':p.pk,'creator':getattr(getattr(p.photographer,'profile',None),'display_name','Creator'),'amount':str(p.amount),'status':p.status,'date':p.created_at,'note':p.note} for p in Payout.objects.select_related('photographer').order_by('-created_at')]})
