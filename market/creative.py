"""Creative tools and authenticated marketplace collaboration."""
import base64
import io
from datetime import timedelta
from PIL import Image, ImageEnhance, ImageFilter, ImageOps
import numpy as np
from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.http import FileResponse
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from .models import Photo, Auction, AuctionBid, ClientGallery, DirectMessage, CopyrightMatch, CreatorPost, MarketplaceRequest, Order, OrderItem
from .discovery import read_image, quality, dhash, matches_for
from .ai import available, image_embedding, ranked_photos
from .views import photo_data, text_field, id_field, price_field, role
from .commerce import FEE_RATE, money


def name(user):
    return getattr(getattr(user, 'profile', None), 'display_name', user.username)


def creator(user):
    if role(user) != 'photographer':
        raise PermissionDenied('Photographer account required.')


def image_data(image, format='JPEG'):
    output = io.BytesIO()
    image.save(output, format=format, quality=90)
    mime = 'png' if format == 'PNG' else 'jpeg'
    return 'data:image/'+mime+';base64,'+base64.b64encode(output.getvalue()).decode()


@api_view(['POST'])
@permission_classes([AllowAny])
def enhance(request):
    original, _ = read_image(request.FILES.get('image'))
    original.thumbnail((1600, 1600))
    mode = request.data.get('mode', 'auto')
    before = quality(original,image_embedding(original) if available() else None)
    result = original.copy()
    if mode == 'neural_upscale':
        from .neural_image import neural_upscale
        result = neural_upscale(original)
    elif mode == 'neural_background':
        from .neural_image import neural_background
        result = neural_background(original)
    elif mode == 'upscale':
        result = result.resize((result.width*2, result.height*2), Image.Resampling.LANCZOS)
        result = result.filter(ImageFilter.UnsharpMask(radius=1.2, percent=65, threshold=3))
    elif mode == 'background':
        rgba = np.array(result.convert('RGBA'))
        border = np.concatenate([rgba[0,:,:3], rgba[-1,:,:3], rgba[:,0,:3], rgba[:,-1,:3]])
        background = np.median(border, axis=0)
        distance = np.linalg.norm(rgba[:,:,:3].astype(float)-background, axis=2)
        rgba[:,:,3] = np.clip((distance-15)*5, 0, 255).astype('uint8')
        result = Image.fromarray(rgba)
    elif mode == 'auto':
        result = ImageOps.autocontrast(result, cutoff=1)
        if before['exposure'] < 75:
            gray = np.asarray(result.convert('L')).mean()
            result = ImageEnhance.Brightness(result).enhance(max(.8,min(1.25,127/max(1,gray))))
        result = ImageEnhance.Color(result).enhance(1.08)
        result = result.filter(ImageFilter.UnsharpMask(radius=1.5, percent=90, threshold=3))
        if available():
            gentle=Image.blend(original,result,.55)
            result=max((gentle,result),key=lambda candidate:quality(candidate,image_embedding(candidate))['overall'])
    else:
        raise ValidationError('Unknown enhancement mode.')
    return Response({'before':image_data(original), 'after':image_data(result,'PNG' if mode in ('background','neural_background') else 'JPEG'), 'before_quality':before, 'after_quality':quality(result.convert('RGB'),image_embedding(result.convert('RGB')) if available() else None), 'width':result.width, 'height':result.height})


@api_view(['POST'])
@permission_classes([AllowAny])
def assistant(request):
    query = text_field(request.data, 'query', 500)
    photos = Photo.objects.filter(status='approved').select_related('owner','category')
    budget = request.data.get('budget')
    if budget:
        photos = photos.filter(price__lte=price_field(budget))
    color = request.data.get('color')
    if color:
        photos = photos.filter(dominant_color=color)
    ranked, ai = ranked_photos(query, photos)
    return Response({'answer':f'Found {len(ranked)} available photographs for your brief. Explore these ranked suggestions and check the individual license terms.', 'ai':ai, 'results':[photo_data(p) for p in ranked[:8]]})


@api_view(['GET','POST'])
def copyright_monitor(request):
    creator(request.user)
    if request.method == 'POST':
        image, digest = read_image(request.FILES.get('image'))
        vector = image_embedding(image) if available() else []
        source = str(request.data.get('source_url','')).strip()[:500]
        if source and not source.startswith(('http://','https://')):
            raise ValidationError('Enter a valid web source URL.')
        matches = matches_for(digest,dhash(image),vector,Photo.objects.filter(owner=request.user))
        for match in matches:
            match['title']=Photo.objects.get(pk=match['photo_id']).title
            CopyrightMatch.objects.create(owner=request.user,photo_id=match['photo_id'],source_url=source,match_type=match['kind'],score=match['similarity'] or 0)
    else:
        matches = []
        for photo in Photo.objects.filter(owner=request.user):
            for match in matches_for(photo.file_hash, photo.perceptual_hash, photo.embedding, Photo.objects.exclude(owner=request.user)):
                if match['kind'] in ('exact','near_duplicate'):
                    matches.append({'owned_photo':photo.title,'title':Photo.objects.get(pk=match['photo_id']).title,**match})
    return Response({'matches':matches,'history':[{'photo':m.photo.title,'source':m.source_url,'kind':m.match_type,'score':m.score,'date':m.created_at} for m in CopyrightMatch.objects.filter(owner=request.user).select_related('photo').order_by('-id')[:50]]})


def auction_data(a):
    top = a.bids.order_by('-amount','id').first()
    return {'id':a.id,'photo':photo_data(a.photo),'minimum':str(a.minimum),'top':str(top.amount) if top else None,'bid_count':a.bids.count(),'ends_at':a.ends_at,'closed':a.closed,'expired':a.ends_at<=timezone.now(),'winner':name(a.winner) if a.winner else None,'owner':a.photo.owner_id,'winning_order':a.winning_order_id}


@api_view(['GET','POST'])
@permission_classes([AllowAny])
def auctions(request):
    if request.method == 'POST':
        if not request.user.is_authenticated: raise PermissionDenied()
        creator(request.user)
        with transaction.atomic():
            photo = get_object_or_404(Photo.objects.select_for_update(),pk=id_field(request.data,'photo'),owner=request.user,status='approved')
            if Auction.objects.filter(photo=photo,closed=False).exists(): raise ValidationError('This photo already has an auction awaiting closure.')
            try: hours=int(request.data.get('hours',24))
            except (TypeError,ValueError): raise ValidationError('Invalid duration.')
            if not 1<=hours<=168: raise ValidationError('Duration must be 1–168 hours.')
            a=Auction.objects.create(photo=photo,minimum=price_field(request.data.get('minimum')),ends_at=timezone.now()+timedelta(hours=hours))
        return Response(auction_data(a),status=201)
    return Response([auction_data(a) for a in Auction.objects.filter(photo__status='approved').select_related('photo','winner').order_by('-id')[:100]])


@api_view(['POST'])
def auction_action(request, pk):
    with transaction.atomic():
        a=get_object_or_404(Auction.objects.select_for_update(),pk=pk)
        if a.closed: raise ValidationError('Auction is closed.')
        if request.data.get('action')=='close':
            if request.user.id!=a.photo.owner_id: raise PermissionDenied()
            if a.ends_at>timezone.now(): raise ValidationError('Auction has not ended.')
            top=a.bids.order_by('-amount','id').first()
            a.winner=top.bidder if top else None
            a.closed=True
            if top:
                order=Order.objects.create(customer=top.bidder,total=top.amount,subtotal=top.amount)
                OrderItem.objects.create(order=order,photo=a.photo,title_snapshot=a.photo.title,price_snapshot=top.amount,license_snapshot=a.photo.license_terms,fee_snapshot=money(top.amount*FEE_RATE),license_kind='standard')
                a.winning_order=order
            a.save(update_fields=['winner','closed','winning_order'])
        else:
            if request.user.id==a.photo.owner_id or a.ends_at<=timezone.now() or a.photo.status!='approved': raise ValidationError('Bidding is unavailable.')
            amount=price_field(request.data.get('amount'))
            top=a.bids.order_by('-amount').first()
            if amount<a.minimum or (top and amount<=top.amount): raise ValidationError('Bid must meet the minimum and exceed the highest bid.')
            AuctionBid.objects.create(auction=a,bidder=request.user,amount=amount)
    return Response(auction_data(a))


def gallery_data(g):
    return {'id':g.id,'title':g.title,'owner':name(g.owner),'owner_id':g.owner_id,'client':name(g.client),'photos':[dict(photo_data(p),preview=f'/api/creative/galleries/{g.pk}/photos/{p.pk}',private=p.status!='approved') for p in g.photos.exclude(status='rejected')]}


@api_view(['GET','POST'])
def galleries(request):
    if request.method=='POST':
        creator(request.user)
        client=get_object_or_404(User,email=text_field(request.data,'email',254),is_active=True)
        if client==request.user: raise ValidationError('Choose a different client.')
        ids=request.data.get('photos',[])
        if not isinstance(ids,list) or not ids or len(ids)>100: raise ValidationError('Select 1–100 photos.')
        selected=list(Photo.objects.filter(id__in=ids,owner=request.user).exclude(status='rejected'))
        if len(selected)!=len(set(ids)): raise ValidationError('Select photographs that belong to your account.')
        with transaction.atomic():
            g=ClientGallery.objects.create(owner=request.user,client=client,title=text_field(request.data,'title'))
            g.photos.set(selected)
        return Response(gallery_data(g),status=201)
    return Response([gallery_data(g) for g in ClientGallery.objects.filter(Q(owner=request.user)|Q(client=request.user)).order_by('-id')])


@api_view(['GET'])
def gallery_preview(request,pk,photo):
    gallery=get_object_or_404(ClientGallery.objects.filter(Q(owner=request.user)|Q(client=request.user)),pk=pk)
    item=get_object_or_404(gallery.photos.exclude(status='rejected'),pk=photo)
    response=FileResponse(item.preview.open('rb'),content_type='image/jpeg')
    response['Cache-Control']='private, no-store'
    return response

@api_view(['DELETE'])
def revoke_gallery(request,pk):
    get_object_or_404(ClientGallery,pk=pk,owner=request.user).delete()
    return Response(status=204)


@api_view(['GET','POST'])
def messages(request):
    user=request.user
    if request.method=='POST':
        recipient=get_object_or_404(User,pk=id_field(request.data,'recipient'),is_active=True)
        if recipient==user: raise ValidationError('Choose another account.')
        DirectMessage.objects.create(sender=user,recipient=recipient,body=text_field(request.data,'body',2000))
    peer=request.query_params.get('peer') or request.data.get('recipient')
    people={}
    for m in DirectMessage.objects.filter(Q(sender=user)|Q(recipient=user)).select_related('sender','recipient').order_by('-id')[:500]:
        other=m.recipient if m.sender_id==user.id else m.sender
        if other.id not in people: people[other.id]={'id':other.id,'name':name(other),'last':m.body,'unread':0}
        if m.recipient_id==user.id and not m.read_at: people[other.id]['unread']+=1
    thread=[]
    if peer:
        other=get_object_or_404(User,pk=peer,is_active=True)
        qs=DirectMessage.objects.filter(Q(sender=user,recipient=other)|Q(sender=other,recipient=user))
        qs.filter(recipient=user,read_at__isnull=True).update(read_at=timezone.now())
        thread=[{'id':m.id,'sender':m.sender_id,'name':name(m.sender),'body':m.body,'date':m.created_at} for m in reversed(list(qs.select_related('sender').order_by('-id')[:200]))]
    return Response({'contacts':list(people.values()),'thread':thread})


@api_view(['GET'])
def contacts(request):
    return Response([{'id':u.id,'name':name(u)} for u in User.objects.filter(is_active=True,profile__role='photographer').exclude(pk=request.user.id).select_related('profile')[:100]])


@api_view(['GET','POST'])
@permission_classes([AllowAny])
def posts(request):
    kinds=('forum','collaboration','tutorial','workshop','challenge')
    if request.method=='POST':
        if not request.user.is_authenticated: raise PermissionDenied()
        kind=request.data.get('kind')
        if kind not in kinds: raise ValidationError('Invalid post type.')
        CreatorPost.objects.create(author=request.user,kind=kind,title=text_field(request.data,'title'),body=text_field(request.data,'body',3000))
    return Response([{'id':p.id,'kind':p.kind,'title':p.title,'body':p.body,'author':name(p.author),'author_id':p.author_id,'participants':p.participants.count(),'joined':request.user.is_authenticated and p.participants.filter(pk=request.user.pk).exists()} for p in CreatorPost.objects.select_related('author').order_by('-id')[:100]])


@api_view(['POST'])
def join_post(request,pk):
    p=get_object_or_404(CreatorPost,pk=pk);p.participants.add(request.user)
    return Response({'participants':p.participants.count()})


@api_view(['GET','POST'])
def marketplace_requests(request):
    if request.method=='POST':
        kind=request.data.get('kind')
        if kind not in ('print','frame','contract','gift','affiliate','limited-edition'): raise ValidationError('Invalid request type.')
        photo=get_object_or_404(Photo,pk=id_field(request.data,'photo'),status='approved') if request.data.get('photo') else None
        MarketplaceRequest.objects.create(customer=request.user,photo=photo,kind=kind,details=text_field(request.data,'details',2000))
    qs=MarketplaceRequest.objects.filter(customer=request.user) if not request.user.is_staff else MarketplaceRequest.objects.all()
    return Response([{'id':r.id,'kind':r.kind,'photo':r.photo.title if r.photo else None,'details':r.details,'status':r.status} for r in qs.order_by('-id')[:100]])



@api_view(['POST'])
@permission_classes([AllowAny])
def authenticity(request):
    upload=request.FILES.get('image')
    image,digest=read_image(upload)
    upload.seek(0)
    with Image.open(upload) as source:
        metadata=source.getexif()
        software=str(metadata.get(305,''))[:160]
        camera=' '.join(str(metadata.get(key,'')) for key in (271,272)).strip()[:160]
        format_name=source.format
    vector=image_embedding(image) if available() else []
    candidates=matches_for(digest,dhash(image),vector,Photo.objects.filter(status='approved'))
    return Response({'sha256':digest,'format':format_name,'camera':camera,'software':software,'width':image.width,'height':image.height,'catalog_matches':candidates,'assessment':'Metadata and catalog match signals only. Authenticity or manipulation cannot be determined from these signals alone.'})


@api_view(['GET'])
@permission_classes([AllowAny])
def demand(request):
    from django.db.models import Sum
    from django.conf import settings
    from django.core.cache import cache
    from redis.exceptions import RedisError
    if settings.REDIS_URL:
        try:
            existing=cache.get('market-demand-v1')
            if existing is not None:return Response(existing)
        except RedisError:pass
    from .models import Category, PhotoView, OrderItem, Wishlist
    cutoff=timezone.now()-timedelta(days=30)
    older=timezone.now()-timedelta(days=60)
    signals=[]
    for category in Category.objects.all():
        views=PhotoView.objects.filter(photo__category=category,viewed_at__gte=cutoff).aggregate(n=Sum('count'))['n'] or 0
        orders=OrderItem.objects.filter(photo__category=category,order__status='paid',order__created_at__gte=cutoff).count()
        previous=OrderItem.objects.filter(photo__category=category,order__status='paid',order__created_at__gte=older,order__created_at__lt=cutoff).count()
        saves=Wishlist.objects.filter(photo__category=category).count()
        signals.append({'category':category.name,'recent_sales':orders,'previous_sales':previous,'recent_view_count':views,'wishlist_saves':saves,'projected_sales':max(0,orders+(orders-previous)),'score':orders*5+views+saves})
    ordered=sorted(signals,key=lambda signal:-signal['score'])
    if settings.REDIS_URL:
        try:cache.set('market-demand-v1',ordered,60)
        except RedisError:pass
    return Response(ordered)



