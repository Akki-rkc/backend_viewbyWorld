from decimal import Decimal, InvalidOperation
from uuid import UUID, uuid4
import hashlib
import json
from io import BytesIO
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction, IntegrityError
from django.db.models import Q, F, Avg, Count, Sum
from django.conf import settings
from django.core import signing
from django.core.cache import cache
from django.http import FileResponse
from django.core.files.base import ContentFile
from django.shortcuts import get_object_or_404
from django.views.decorators.csrf import ensure_csrf_cookie, csrf_protect
from django.middleware.csrf import get_token
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.exceptions import ValidationError, PermissionDenied
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from .models import *
from .media import build_preview
from .ai import visual_metadata, ranked_photos, available
from .commerce import LICENSES, FEE_RATE, money, license_option, coupon_for, fill_paid_order, creator_balance
from .accounts import send_verification, check_login_totp, issue_registration_otp, verify_registration_otp
from .throttles import LoginThrottle, RegistrationThrottle, OtpThrottle
from .discovery import translate_query
from .community import membership_discount
from .management_tools import flag_failed_attempts
from PIL import Image, ImageOps

def role(user):
    return 'admin' if user.is_staff else (user.profile.role if hasattr(user,'profile') else 'customer')

def user_data(user):
    if not user.is_authenticated: return None
    profile = getattr(user,'profile',None)
    return {'id':user.id,'email':user.email,'name':profile.display_name if profile else user.username,'role':role(user),'bio':profile.bio if profile else '', 'location':profile.location if profile else '', 'website':profile.website if profile else '', 'email_verified':bool(profile and profile.email_verified),'totp_enabled':bool(profile and profile.totp_secret),'story':profile.story if profile else '','cover_photo_id':profile.cover_photo_id if profile else None,'verification_status':profile.verification_status if profile else 'unverified','personalization':profile.personalization if profile else True}

def preview_delivery_urls(photo,thumbnail_size=640):
    """Use Cloudinary's CDN for public, watermarked previews when configured."""
    fallback=(f'/api/photos/{photo.pk}/preview',f'/api/photos/{photo.pk}/thumbnail?size={thumbnail_size}')
    storage=getattr(settings,'STORAGES',{}).get('default',{}).get('BACKEND','')
    if photo.status!='approved' or storage!='cloudinary_storage.storage.MediaCloudinaryStorage':return fallback
    try:
        from cloudinary import CloudinaryImage
        image=CloudinaryImage(photo.preview.name)
        return (
            image.build_url(width=1600,height=1600,crop='limit',quality='auto',fetch_format='auto',secure=True),
            image.build_url(width=thumbnail_size,height=thumbnail_size,crop='limit',quality='auto',fetch_format='auto',secure=True),
        )
    except Exception:
        return fallback

def photo_data(p):
    if hasattr(p,'rating_count'):rating=p.rating_average or 0;rating_count=p.rating_count
    else:
        ratings=p.reviews.aggregate(rating=Avg('rating'),count=Count('id'));rating=ratings['rating'] or 0;rating_count=ratings['count']
    preview_url,thumbnail_url=preview_delivery_urls(p)
    return {'id':p.id,'title':p.title,'description':p.description,'price':str(p.price),'category':p.category.name,'category_id':p.category_id,'photographer':user_data(p.owner)['name'],'photographer_id':p.owner_id,'width':p.width,'height':p.height,'status':p.status,'license_terms':p.license_terms,'preview':preview_url,'thumbnail':thumbnail_url,'tags':p.tags,'color':p.dominant_color,'rating':rating,'rating_count':rating_count,'license_options':[license_option(p,k) for k in LICENSES],'location_name':p.location_name,'latitude':float(p.latitude) if p.latitude is not None else None,'longitude':float(p.longitude) if p.longitude is not None else None,'location_kind':p.location_kind,'quality':p.quality_metrics}

def photo_query_stats(queryset):
    """Load relations and rating aggregates in one query for photo collections."""
    return queryset.select_related('owner','owner__profile','category').annotate(
        rating_average=Avg('reviews__rating'), rating_count=Count('reviews',distinct=True)
    )

def comparison_photo_data(p):
    profile=getattr(p.owner,'profile',None)
    preview_url,thumbnail_url=preview_delivery_urls(p,320)
    return {'id':p.id,'title':p.title,'description':p.description,'price':str(p.price),'category':p.category.name,'photographer':profile.display_name if profile else p.owner.username,'preview':preview_url,'thumbnail':thumbnail_url}

def invalidate_photo_catalog_cache():
    try:cache.set('photo-catalog-version',uuid4().hex,None)
    except Exception:pass

def order_data(o):
    kind = 'gift' if hasattr(o,'gift_card') else 'fulfillment' if hasattr(o,'fulfillment') else 'photo'
    return {'id':o.id,'kind':kind,'total':str(o.total),'subtotal':str(o.subtotal or o.total),'discount':str(o.discount),'coupon':o.coupon_code,'status':o.status,'currency':o.currency,'created_at':o.created_at,'items':[{'id':i.id,'photo_id':i.photo_id,'title':i.title_snapshot,'price':str(i.price_snapshot),'terms':i.license_snapshot,'license_kind':i.license_kind,'license_id':getattr(getattr(i,'license',None),'id',None)} for i in o.items.all()]}

def text_field(data,key,limit=160):
    value=str(data.get(key,'')).strip()
    if not value or len(value)>limit: raise ValidationError({key:f'Required, maximum {limit} characters.'})
    return value

def price_field(value):
    try:
        amount=Decimal(str(value))
        if not amount.is_finite() or amount<=0 or amount>=100000000 or amount!=amount.quantize(Decimal('.01')): raise ValueError()
        return amount
    except (ValueError,InvalidOperation): raise ValidationError({'price':'Enter a positive price with at most two decimal places.'})

def id_field(data,key):
    try:
        value=int(str(data.get(key,'')))
        if value<1: raise ValueError()
        return value
    except ValueError: raise ValidationError({key:'Select a valid identifier.'})

def set_photo_location(photo,data):
    if not any(k in data for k in ('location_name','latitude','longitude')):return
    previous=(photo.location_name,photo.latitude,photo.longitude)
    name=str(data.get('location_name',photo.location_name)).strip()[:150]
    lat=data.get('latitude',photo.latitude);lon=data.get('longitude',photo.longitude)
    if lat in ('',None) and lon in ('',None):photo.latitude=None;photo.longitude=None
    else:
        try:
            lat=Decimal(str(lat));lon=Decimal(str(lon))
            if not lat.is_finite() or not lon.is_finite() or not -90<=lat<=90 or not -180<=lon<=180 or not name:raise ValueError()
        except (ValueError,InvalidOperation):raise ValidationError({'location':'Provide a place name, latitude -90 to 90, and longitude -180 to 180.'})
        photo.latitude=lat.quantize(Decimal('.00001'));photo.longitude=lon.quantize(Decimal('.00001'))
    photo.location_name=name
    if previous!=(photo.location_name,photo.latitude,photo.longitude):photo.location_kind='reported'

def require_role(request,expected):
    if role(request.user)!=expected: raise PermissionDenied('This action requires '+expected+' access.')

def require_verified_email(request):
    if settings.REQUIRE_VERIFIED_EMAIL and not getattr(getattr(request.user,'profile',None),'email_verified',False):
        raise PermissionDenied('Please verify your email before continuing.')

@ensure_csrf_cookie
@api_view(['GET'])
@permission_classes([AllowAny])
def session(request):
    response=Response(user_data(request.user))
    response['X-CSRFToken']=get_token(request)
    return response

@api_view(['POST'])
@permission_classes([AllowAny])
@csrf_protect
@throttle_classes([RegistrationThrottle])
def register(request):
    email=text_field(request.data,'email',150).lower(); name=text_field(request.data,'name',100)
    from django.core.validators import validate_email
    try: validate_email(email)
    except DjangoValidationError: raise ValidationError({'email':'Enter a valid email.'})
    kind=request.data.get('role','customer')
    if kind not in ['customer','photographer']: raise ValidationError({'role':'Invalid account type.'})
    password=request.data.get('password','')
    if not isinstance(password,str): raise ValidationError({'password':'Invalid password.'})
    if request.data.get('confirm_password')!=password:raise ValidationError({'confirm_password':'Passwords do not match.'})
    user=User(username=email,email=email)
    try: validate_password(password,user)
    except DjangoValidationError as exc: raise ValidationError({'password':exc.messages})
    if User.objects.filter(username=email).exists():raise ValidationError({'email':'An account with this email already exists.'})
    return Response(issue_registration_otp(request,email,name,kind,password))

@api_view(['POST'])
@permission_classes([AllowAny])
@csrf_protect
@throttle_classes([OtpThrottle])
def verify_registration(request):
    pending=verify_registration_otp(request,str(request.data.get('email_otp','')).strip())
    user=User(username=pending['email'],email=pending['email'],password=pending['password_hash'])
    try:
        with transaction.atomic():
            user.save();Profile.objects.create(user=user,role=pending['account_type'],display_name=pending['name'],email_verified=True)
    except IntegrityError:raise ValidationError({'email':'An account with this email already exists.'})
    login(request,user);return Response(user_data(user),status=201)

@api_view(['POST'])
@permission_classes([AllowAny])
@csrf_protect
@throttle_classes([LoginThrottle])
def sign_in(request):
    email=str(request.data.get('email','')).lower().strip()
    user=authenticate(request,username=email,password=request.data.get('password',''))
    if user is None: raise ValidationError({'detail':'Incorrect email or password.'})
    profile=getattr(user,'profile',None)
    if profile and profile.totp_secret:
        code=str(request.data.get('code','')).strip()
        if not code:return Response({'totp_required':True})
        check_login_totp(user,code)
    login(request,user); return Response(user_data(user))

@api_view(['POST'])
def sign_out(request): logout(request); return Response(status=204)

@api_view(['PATCH'])
def profile(request):
    p=get_object_or_404(Profile,user=request.user)
    p.display_name=text_field(request.data,'name',100); p.bio=str(request.data.get('bio',''))[:2000]
    p.location=str(request.data.get('location',p.location))[:100]
    website=str(request.data.get('website',p.website)).strip()
    if website:
        from django.core.validators import URLValidator
        try:URLValidator(schemes=['http','https'])(website)
        except DjangoValidationError:raise ValidationError({'website':'Enter a valid HTTP or HTTPS website.'})
    p.website=website[:200];p.story=str(request.data.get('story',p.story))[:5000]
    if 'personalization' in request.data:p.personalization=request.data['personalization'] is True
    if 'cover_photo_id' in request.data:
        p.cover_photo=get_object_or_404(Photo,pk=id_field(request.data,'cover_photo_id'),owner=request.user,status='approved') if request.data['cover_photo_id'] else None
    p.save()
    invalidate_photo_catalog_cache()
    return Response(user_data(request.user))

@api_view(['GET'])
@permission_classes([AllowAny])
def categories(request): return Response(list(Category.objects.values('id','name')))

@api_view(['GET','POST'])
@permission_classes([AllowAny])
def photos(request):
    if request.method=='POST':
        if not request.user.is_authenticated: raise PermissionDenied('Sign in first.')
        require_role(request,'photographer')
        require_verified_email(request)
        if str(request.data.get('rights_confirmed','')).lower() not in ('true','1'): raise ValidationError({'rights_confirmed':'Confirm your image rights.'})
        upload=request.FILES.get('image')
        if not upload: raise ValidationError({'image':'Choose an image.'})
        title=text_field(request.data,'title'); desc=text_field(request.data,'description',5000); price=price_field(request.data.get('price'))
        category=get_object_or_404(Category,pk=id_field(request.data,'category'))
        preview,w,h=build_preview(upload)
        p=Photo(owner=request.user,category=category,title=title,description=desc,price=price,original=upload,preview=preview,width=w,height=h,rights_confirmed=True)
        set_photo_location(p,request.data)
        try: p.save()
        except Exception:
            for f in (p.original,p.preview):
                if f._committed: f.delete(save=False)
            raise
        if settings.VBW_ASYNC_INDEXING:
            from kombu.exceptions import OperationalError
            from .tasks import index_uploaded_photo
            try:
                index_uploaded_photo.apply_async(args=[p.pk], retry=False)
            except OperationalError:
                visual_metadata(p)
        else:
            visual_metadata(p)
        return Response(photo_data(p),status=201)
    compact=request.query_params.get('compact')=='1'
    key_data={key:request.query_params.get(key,'') for key in ('q','category','min_price','max_price','orientation','resolution','color','sort','mode','page','selected','compact')};key_data['host']=request.get_host()
    try:version=cache.get('photo-catalog-version','1')
    except Exception:version='1'
    digest=hashlib.sha256(json.dumps([version,key_data],sort_keys=True,separators=(',',':')).encode()).hexdigest()
    cache_key='photo-catalog-v2:'+digest
    try:
        cached=cache.get(cache_key)
        if isinstance(cached,dict):
            response=Response(cached)
            response['Cache-Control']='public, max-age=15, stale-while-revalidate=30'
            return response
    except Exception:pass
    qs=photo_query_stats(Photo.objects.filter(status='approved'))
    q=request.query_params.get('q','').strip(); translated=translate_query(q); cat=request.query_params.get('category')
    ai_mode=request.query_params.get('mode')=='ai'
    if q and not ai_mode: qs=qs.filter(Q(title__icontains=translated)|Q(description__icontains=translated)|Q(category__name__icontains=translated)|Q(owner__profile__display_name__icontains=translated)|Q(tags__contains=[translated.lower()]))
    if cat: qs=qs.filter(category_id=cat) if cat.isdigit() else qs.none()
    for key,lookup in [('min_price','price__gte'),('max_price','price__lte')]:
        if request.query_params.get(key): qs=qs.filter(**{lookup:price_field(request.query_params[key])})
    orientation=request.query_params.get('orientation')
    if orientation=='landscape':qs=qs.filter(width__gt=F('height'))
    elif orientation=='portrait':qs=qs.filter(height__gt=F('width'))
    elif orientation=='square':qs=qs.filter(width=F('height'))
    resolution=request.query_params.get('resolution')
    if resolution and resolution.isdigit():qs=qs.filter(Q(width__gte=int(resolution))|Q(height__gte=int(resolution)))
    if request.query_params.get('color'):qs=qs.filter(dominant_color=request.query_params['color'])
    order=request.query_params.get('sort','newest'); qs=qs.order_by({'price_low':'price','price_high':'-price','newest':'-created_at'}.get(order,'-created_at'),'id')
    used_ai=False
    if ai_mode and q:qs,used_ai=ranked_photos(q,qs)
    if ai_mode and q and order in ('price_low','price_high'):
        qs=sorted(qs,key=lambda p:p.price,reverse=order=='price_high')
    paginator=PageNumberPagination(); page=paginator.paginate_queryset(qs,request)
    rows=[comparison_photo_data(p) for p in page] if compact else [photo_data(p) for p in page]
    response=paginator.get_paginated_response(rows)
    if compact:
        selected=request.query_params.get('selected','')
        response.data['selected']=None
        if selected.isdigit():
            chosen=Photo.objects.filter(pk=int(selected),status='approved').select_related('owner','owner__profile','category').first()
            if chosen:response.data['selected']=comparison_photo_data(chosen)
    response.data['ai_available']=available();response.data['ai_used']=used_ai;response.data['translated_query']=translated
    response['Cache-Control']='public, max-age=15, stale-while-revalidate=30'
    try:cache.set(cache_key,dict(response.data),30)
    except Exception:pass
    return response

def accessible_photo(request,pk):
    qs=Photo.objects.all()
    if not request.user.is_authenticated: qs=qs.filter(status='approved')
    elif not request.user.is_staff: qs=qs.filter(Q(status='approved')|Q(owner=request.user)|Q(orderitem__order__customer=request.user,orderitem__order__status='paid')).distinct()
    return get_object_or_404(photo_query_stats(qs),pk=pk)

@api_view(['GET','PATCH'])
@permission_classes([AllowAny])
def photo_detail(request,pk):
    p=accessible_photo(request,pk)
    if request.method=='PATCH':
        if not request.user.is_authenticated or p.owner_id!=request.user.id: raise PermissionDenied('Only the owner may edit this photo.')
        if request.data.get('status')=='withdrawn': p.status='withdrawn'
        else:
            p.title=text_field(request.data,'title'); p.description=text_field(request.data,'description',5000); p.price=price_field(request.data.get('price')); p.category=get_object_or_404(Category,pk=id_field(request.data,'category')); p.status='pending';set_photo_location(p,request.data)
        p.save()
        invalidate_photo_catalog_cache()
    return Response(photo_data(p))

@api_view(['GET'])
@permission_classes([AllowAny])
def preview(request,pk):
    p=accessible_photo(request,pk)
    return FileResponse(p.preview.open('rb'),content_type='image/jpeg')

@api_view(['GET'])
@permission_classes([AllowAny])
def thumbnail(request,pk):
    p=accessible_photo(request,pk)
    try:requested_size=int(request.query_params.get('size','640'))
    except (TypeError,ValueError):size=640
    else:size=min((320,640,960),key=lambda value:abs(value-requested_size))
    base=f'preview-thumbnails/{pk}-{size}'
    for ext,content_type in (('webp','image/webp'),('jpg','image/jpeg')):
        name=f'{base}.{ext}'
        if p.preview.storage.exists(name):
            response=FileResponse(p.preview.storage.open(name,'rb'),content_type=content_type)
            response['Cache-Control']='public, max-age=86400, immutable'
            return response
    with p.preview.open('rb') as source:
        image=ImageOps.exif_transpose(Image.open(source)).convert('RGB')
        image.thumbnail((size,size),Image.Resampling.LANCZOS)
    output=BytesIO()
    try:
        image.save(output,format='WEBP',quality=78,method=5);ext='webp';content_type='image/webp'
    except (OSError,ValueError):
        output=BytesIO();image.save(output,format='JPEG',quality=78,optimize=True);ext='jpg';content_type='image/jpeg'
    name=f'{base}.{ext}'
    if not p.preview.storage.exists(name):p.preview.storage.save(name,ContentFile(output.getvalue()))
    response=FileResponse(p.preview.storage.open(name,'rb'),content_type=content_type)
    response['Cache-Control']='public, max-age=86400, immutable'
    return response

@api_view(['GET'])
def photographer(request):
    require_role(request,'photographer')
    photos=PageNumberPagination();photos.page_size=20;photos.page_query_param='photos_page'
    sales=PageNumberPagination();sales.page_size=20;sales.page_query_param='sales_page'
    listings=photos.paginate_queryset(Photo.objects.filter(owner=request.user).select_related('owner','owner__profile','category').annotate(rating_average=Avg('reviews__rating'),rating_count=Count('reviews',distinct=True)).order_by('-created_at'),request)
    sold=sales.paginate_queryset(OrderItem.objects.filter(photo__owner=request.user,order__status='paid').select_related('order').order_by('-order__created_at','-id'),request)
    balance=creator_balance(request.user)
    audience={'views':PhotoView.objects.filter(photo__owner=request.user).aggregate(total=Sum('count'))['total'] or 0,'downloads':DownloadLog.objects.filter(license__item__photo__owner=request.user).count(),'wishlists':Wishlist.objects.filter(photo__owner=request.user).count(),'followers':Follow.objects.filter(creator=request.user).count()}
    return Response({'photos':[photo_data(p) for p in listings],'photos_count':photos.page.paginator.count,'photos_next':photos.page.has_next(),'sales':[{'order':i.order_id,'title':i.title_snapshot,'price':str(i.price_snapshot),'date':i.order.created_at,'fee':str(i.fee_snapshot),'net':str(i.price_snapshot-i.discount_snapshot-i.fee_snapshot)} for i in sold],'sales_count':sales.page.paginator.count,'sales_next':sales.page.has_next(),'revenue':str(balance['gross']),'balance':{k:str(v) for k,v in balance.items()},'audience':audience})

@api_view(['GET','POST'])
def cart(request):
    if request.method=='POST':
        p=get_object_or_404(Photo,status='approved',pk=id_field(request.data,'photo_id'))
        kind=request.data.get('license_kind','standard');license_option(p,kind)
        CartItem.objects.update_or_create(user=request.user,photo=p,defaults={'license_kind':kind})
    items=CartItem.objects.filter(user=request.user).select_related('photo','photo__category','photo__owner')
    options=[(i,license_option(i.photo,i.license_kind)) for i in items]
    return Response({'items':[{'id':i.id,'photo':photo_data(i.photo),'license_kind':i.license_kind,'price':str(o['price']),'license_label':o['label']} for i,o in options],'total':str(sum((o['price'] for i,o in options),Decimal('0')))})

@api_view(['DELETE'])
def cart_delete(request,pk):
    get_object_or_404(CartItem,user=request.user,pk=pk).delete(); return Response(status=204)

@api_view(['GET','POST'])
def orders(request):
    if request.method=='POST':
        require_verified_email(request)
        with transaction.atomic():
            User.objects.select_for_update().get(pk=request.user.pk)
            cart_items=list(CartItem.objects.filter(user=request.user).select_related('photo'))
            if not cart_items: raise ValidationError({'detail':'Your cart is empty.'})
            current={p.id:p for p in Photo.objects.select_for_update().filter(id__in=[i.photo_id for i in cart_items])}
            if any(current[i.photo_id].status!='approved' for i in cart_items): raise ValidationError({'detail':'Remove unavailable photographs before checkout.'})
            choices=[(item,license_option(current[item.photo_id],item.license_kind)) for item in cart_items]
            subtotal=sum((option['price'] for item,option in choices),Decimal('0'))
            coupon=coupon_for(request.data.get('coupon'))
            member_rate=membership_discount(request.user);coupon_rate=coupon.percent if coupon else 0
            rate=max(member_rate,coupon_rate)
            discount=money(subtotal*Decimal(rate)/100)
            discount_code=coupon.code if coupon and coupon_rate>=member_rate else ('MEMBERSHIP' if member_rate else '')
            order=Order.objects.create(customer=request.user,subtotal=subtotal,discount=discount,total=subtotal-discount,coupon_code=discount_code)
            remaining=discount
            for index,(item,option) in enumerate(choices):
                p=current[item.photo_id];price=option['price']
                share=remaining if index==len(choices)-1 else min(remaining,money(discount*price/subtotal))
                remaining-=share
                OrderItem.objects.create(order=order,photo=p,title_snapshot=p.title,price_snapshot=price,license_snapshot=option['terms'],license_kind=item.license_kind,discount_snapshot=share,fee_snapshot=money((price-share)*FEE_RATE))
            CartItem.objects.filter(pk__in=[i.pk for i in cart_items]).delete()
        return Response(order_data(order),status=201)
    return Response([order_data(o) for o in Order.objects.filter(customer=request.user).select_related('gift_card','fulfillment')])

@api_view(['GET'])
def order_detail(request,pk): return Response(order_data(get_object_or_404(Order,customer=request.user,pk=pk)))

@api_view(['POST'])
def payment(request):
    if not settings.ALLOW_SIMULATED_PAYMENTS:raise PermissionDenied('Simulated payment is disabled.')
    try: event=UUID(str(request.data.get('event_ref')))
    except ValueError: raise ValidationError({'event_ref':'A UUID is required.'})
    outcome=request.data.get('outcome')
    if outcome not in ('success','failed'): raise ValidationError({'outcome':'Invalid simulated payment outcome.'})
    with transaction.atomic():
        order=get_object_or_404(Order.objects.select_for_update(),customer=request.user,pk=id_field(request.data,'order_id'))
        if order.razorpay_order_id:raise ValidationError({'detail':'Complete this order through Razorpay.'})
        existing=Payment.objects.filter(event_ref=event).first()
        if existing and existing.order_id!=order.pk: raise ValidationError({'event_ref':'Event already used.'})
        if existing or order.status=='paid': return Response(order_data(order))
        if order.status!='pending': raise ValidationError({'detail':'The order cannot be paid.'})
        try:
            with transaction.atomic(): Payment.objects.create(order=order,event_ref=event,amount=order.total,status=outcome)
        except IntegrityError: raise ValidationError({'event_ref':'Event already used.'})
        if outcome=='success':fill_paid_order(order)
        else:flag_failed_attempts(order)
    return Response(order_data(order))

@api_view(['GET'])
def licenses(request):
    qs=License.objects.filter(item__order__customer=request.user,item__order__status='paid',active=True).select_related('item','item__photo')
    return Response([{'id':l.id,'title':l.item.title_snapshot,'terms':l.item.license_snapshot,'issued_at':l.issued_at,'preview':f'/api/photos/{l.item.photo_id}/preview','download':f'/api/licenses/{l.id}/download'} for l in qs])

@api_view(['GET'])
def download(request,pk):
    l=get_object_or_404(License,pk=pk,active=True,item__order__customer=request.user,item__order__status='paid')
    token=request.query_params.get('token')
    if token:
        try:payload=signing.loads(token,salt='vbw.download',max_age=300)
        except signing.BadSignature:raise PermissionDenied('Download link has expired or is invalid.')
        if payload!={'license':pk,'user':request.user.pk}:raise PermissionDenied('Download link belongs to another account or license.')
    photo=l.item.photo; stream=photo.original.open('rb'); DownloadLog.objects.create(license=l)
    ext=photo.original.name.rsplit('.',1)[-1]
    return FileResponse(stream,as_attachment=True,filename=f'viewbyworld-{photo.pk}.{ext}')

@api_view(['POST'])
def report_photo(request,pk):
    p=get_object_or_404(Photo,status='approved',pk=pk)
    kind=request.data.get('kind','other')
    if kind not in ('copyright','inappropriate','misleading','other'):raise ValidationError({'kind':'Invalid report type.'})
    Report.objects.create(photo=p,reporter=request.user,reason=text_field(request.data,'reason',2000),kind=kind); return Response(status=201)

@api_view(['GET'])
def admin_dashboard(request):
    require_role(request,'admin')
    photos=PageNumberPagination();photos.page_size=20;photos.page_query_param='photos_page'
    orders=PageNumberPagination();orders.page_size=20;orders.page_query_param='orders_page'
    reports=PageNumberPagination();reports.page_size=20;reports.page_query_param='reports_page'
    photo_rows=photos.paginate_queryset(Photo.objects.select_related('owner','owner__profile','category').annotate(rating_average=Avg('reviews__rating'),rating_count=Count('reviews',distinct=True)).order_by('-created_at'),request)
    order_rows=orders.paginate_queryset(Order.objects.select_related('gift_card','fulfillment').prefetch_related('items').order_by('-created_at'),request)
    report_rows=reports.paginate_queryset(Report.objects.select_related('photo').order_by('-created_at'),request)
    return Response({'photos':[photo_data(p) for p in photo_rows],'photos_next':photos.page.has_next(),'orders':[order_data(o) for o in order_rows],'orders_next':orders.page.has_next(),'reports':[{'id':r.id,'photo':r.photo.title,'photo_id':r.photo_id,'reason':r.reason,'kind':r.kind,'resolved':r.resolved,'resolution':r.resolution,'review_status':'resolved' if r.resolved else r.review_status,'creator_response':r.creator_response,'investigation_note':r.investigation_note} for r in report_rows],'reports_next':reports.page.has_next(),'users':User.objects.count()})

@api_view(['POST'])
def review(request,pk):
    require_role(request,'admin'); decision=request.data.get('decision')
    if decision not in ('approved','rejected','withdrawn'): raise ValidationError({'decision':'Invalid review decision.'})
    reason=str(request.data.get('reason','')).strip()
    if decision!='approved' and not reason: raise ValidationError({'reason':'A reason is required.'})
    with transaction.atomic():
        p=get_object_or_404(Photo.objects.select_for_update(),pk=pk); p.status=decision; p.save(update_fields=['status']); Moderation.objects.create(photo=p,actor=request.user,decision=decision,reason=reason)
    invalidate_photo_catalog_cache()
    return Response(photo_data(p))

@api_view(['POST'])
def resolve(request,pk):
    require_role(request,'admin'); r=get_object_or_404(Report,pk=pk); r.resolution=text_field(request.data,'resolution',2000); r.resolved=True;r.review_status='resolved'; r.save(); return Response(status=204)


