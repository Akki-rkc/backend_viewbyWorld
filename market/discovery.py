"""Content-based discovery, image quality signals and duplicate checks."""
import hashlib
import io
import math
import re
from decimal import Decimal
from statistics import median
from collections import Counter
from functools import lru_cache
import numpy as np
from PIL import Image, ImageOps
from django.db.models import Count, Q, F
from django.conf import settings
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.exceptions import ValidationError,APIException
from .models import Photo, PhotoView, Wishlist, Follow, OrderItem, Profile
from .ai import available, image_embedding, text_embeddings, tag_vectors, TAGS

HINDI = {
    'पहाड़ों':'mountains','पहाड़':'mountains','पर्वत':'mountains','बर्फ':'snow','बर्फीला':'snowy','जंगल':'forest','समुद्र':'ocean','सागर':'ocean','समुद्र तट':'beach','तट':'coast','शहर':'city','रात':'night','सड़क':'street','बारिश':'rain','फूल':'flowers','प्रकृति':'nature','जानवर':'wildlife','तेंदुआ':'leopard','हिम तेंदुआ':'snow leopard','रेगिस्तान':'desert','सूर्यास्त':'sunset','सूर्योदय':'sunrise','झील':'lake','झरना':'waterfall','आकाश':'sky','बादल':'clouds','यात्रा':'travel','हरे':'green','हरा':'green','नीला':'blue','नदी':'river','इमारत':'building','लोग':'people','महिला':'woman','चित्र':'photo','में':'in','का':'of','की':'of','पर':'on','और':'and',
    'pahad':'mountains','pahado':'mountains','barf':'snow','jangal':'forest','samundar':'ocean','sheher':'city','shahar':'city','raat':'night','sadak':'street','baarish':'rain','barish':'rain','phool':'flowers','janwar':'wildlife','tendua':'leopard','registan':'desert','jheel':'lake','suraj':'sun','nadi':'river','neela':'blue','hara':'green','tasveer':'photo','mein':'in','ka':'of','ki':'of',
}

def translate_query(query):
    result=query.lower()
    for source,target in sorted(HINDI.items(),key=lambda item:-len(item[0])):
        result=re.sub(r'(?<!\w)'+re.escape(source)+r'(?!\w)',target,result)
    return result

def read_image(upload):
    if not upload:raise ValidationError({'image':'Choose an image.'})
    if getattr(upload,'size',0)>10*1024*1024:raise ValidationError({'image':'Maximum file size is 10 MB.'})
    try:
        upload.seek(0);raw=upload.read(10*1024*1024+1);upload.seek(0)
        if len(raw)>10*1024*1024:raise ValueError('Too large')
        with Image.open(io.BytesIO(raw)) as original:
            if original.format not in {'JPEG','PNG','WEBP'} or original.width*original.height>40_000_000:raise ValueError('Invalid type or dimensions')
            image=ImageOps.exif_transpose(original).convert('RGB');image.load()
        return image,hashlib.sha256(raw).hexdigest()
    except (ValueError,OSError,Image.DecompressionBombError):raise ValidationError({'image':'Upload a valid JPEG, PNG or WebP up to 10 MB and 40 megapixels.'})

def dhash(image):
    gray=np.asarray(image.convert('L').resize((9,8),Image.Resampling.LANCZOS),dtype=np.int16)
    bits=(gray[:,1:]>gray[:,:-1]).ravel()
    number=0
    for bit in bits:number=(number<<1)|int(bit)
    return f'{number:016x}'

@lru_cache(maxsize=1)
def aesthetic_vectors():return text_embeddings(['a sharp well composed beautiful professional photograph','a blurry poorly exposed poorly composed snapshot'])

def quality(image,embedding=None):
    sample=image.copy();sample.thumbnail((512,512))
    gray=np.asarray(sample.convert('L'),dtype=np.float32)
    if min(gray.shape)<3:gray=np.asarray(sample.resize((3,3)).convert('L'),dtype=np.float32)
    lap=4*gray[1:-1,1:-1]-gray[:-2,1:-1]-gray[2:,1:-1]-gray[1:-1,:-2]-gray[1:-1,2:]
    variance=float(np.var(lap));sharp=100*min(1,math.log1p(variance)/math.log1p(1800))
    clipping=float(np.mean((gray<8)|(gray>247)));exposure=max(0,100*(1-clipping*2.5)-abs(float(gray.mean())-127)/3)
    contrast=min(100,float(gray.std())/65*100)
    resolution=min(100,math.log1p(image.width*image.height/1_000_000)/math.log1p(12)*100)
    gx=np.abs(gray[:,1:]-gray[:,:-1]);gy=np.abs(gray[1:,:]-gray[:-1,:]);energy=np.pad(gx,((0,0),(0,1)))+np.pad(gy,((0,1),(0,0)))
    ys,xs=np.indices(gray.shape);total=float(energy.sum())
    if total>0:
        cx=float((energy*xs).sum()/total)/max(gray.shape[1]-1,1);cy=float((energy*ys).sum()/total)/max(gray.shape[0]-1,1)
        distance=min(math.hypot(cx-x,cy-y) for x in (1/3,2/3) for y in (1/3,2/3));composition=max(0,100-distance*180)
    else:composition=0
    aesthetic=None
    if embedding is not None and available():
        try:
            scores=aesthetic_vectors()@embedding
            aesthetic=float(100/(1+np.exp(-12*(scores[0]-scores[1]))))
        except Exception:pass
    technical=.30*sharp+.22*exposure+.15*contrast+.18*resolution+.15*composition
    overall=technical if aesthetic is None else .8*technical+.2*aesthetic
    round1=lambda n:round(float(n),1)
    tips=[]
    if sharp<55:tips.append('Check focus and motion blur at full resolution.')
    if exposure<70:tips.append('Review clipped highlights and shadows.')
    if resolution<45:tips.append('Consider uploading a higher-resolution original.')
    if composition<55:tips.append('Review subject placement and framing.')
    return {'overall':round1(overall),'sharpness':round1(sharp),'exposure':round1(exposure),'contrast':round1(contrast),'resolution':round1(resolution),'composition':round1(composition),'clip_aesthetic':round1(aesthetic) if aesthetic is not None else None,'megapixels':round(image.width*image.height/1e6,2),'clipping_percent':round1(clipping*100),'tips':tips or ['No major technical warning in these heuristic checks.'],'method':'Technical heuristics and optional CLIP aesthetic comparison; artistic quality is subjective.'}

def cosine(a,b):
    if not len(a) or len(a)!=len(b):return -1.0
    return float(np.dot(a,b))

def matches_for(image_hash,perceptual,vector,photos):
    matches=[]
    for p in photos:
        distance=(int(perceptual,16)^int(p.perceptual_hash,16)).bit_count() if perceptual and p.perceptual_hash else None
        score=cosine(vector,p.embedding)
        if image_hash and p.file_hash==image_hash:kind='exact'
        elif distance is not None and distance<=8 and (score>=.90 or (score<0 and distance<=4)):kind='near_duplicate'
        elif score>=.94:kind='visually_similar'
        else:continue
        matches.append({'photo_id':p.pk,'kind':kind,'distance':distance,'similarity':round(score*100,1) if score>=0 else None})
    return sorted(matches,key=lambda x:({'exact':0,'near_duplicate':1,'visually_similar':2}[x['kind']],-(x['similarity'] or 0)))[:12]

def suggested_price(category,score,megapixels):
    prices=list(Photo.objects.filter(status='approved',category_id=category).values_list('price',flat=True)) if category else []
    if not prices:prices=list(Photo.objects.filter(status='approved').values_list('price',flat=True))
    base=Decimal(str(median(prices))) if prices else Decimal('399')
    factor=Decimal(str(max(.65,min(1.45,.70+score/150+min(megapixels,12)/100))))
    return str((base*factor).quantize(Decimal('1')))

@api_view(['POST'])
@permission_classes([AllowAny])
def reverse_search(request):
    from .views import photo_data,photo_query_stats
    if not available():raise APIException('Local CLIP models must be installed for reverse image search.')
    image,_=read_image(request.FILES.get('image'))
    try:vector=image_embedding(image)
    except Exception:raise APIException('Image encoder unavailable; retry after checking the local CLIP installation.')
    candidates=Photo.objects.filter(status='approved').only('id','embedding').values_list('id','embedding')
    ranked=sorted(((pk,cosine(vector,embedding)) for pk,embedding in candidates if len(embedding)==512),key=lambda item:item[1],reverse=True)[:20]
    ids=[pk for pk,_ in ranked]
    details=photo_query_stats(Photo.objects.filter(pk__in=ids)).in_bulk()
    results=[dict(photo_data(details[pk]),similarity=round(score*100,1)) for pk,score in ranked if pk in details]
    return Response({'results':results,'method':'CLIP image-to-image cosine similarity. Reference image is not saved.'})

@api_view(['POST'])
def analyze_upload(request):
    from .views import require_role,photo_data
    require_role(request,'photographer')
    image,file_hash=read_image(request.FILES.get('image'))
    vector=image_embedding(image) if available() else None
    tags=[TAGS[i] for i in (tag_vectors()@vector).argsort()[-5:][::-1]] if vector is not None else []
    metrics=quality(image,vector)
    photos=Photo.objects.filter(Q(status='approved')|Q(owner=request.user))
    matches=matches_for(file_hash,dhash(image),vector if vector is not None else [],photos)
    public_ids=[m['photo_id'] for m in matches]
    by_id={p.id:p for p in photos.filter(pk__in=public_ids)}
    matches=[dict(m,title=by_id[m['photo_id']].title,preview=f'/api/photos/{m["photo_id"]}/preview') for m in matches if m['photo_id'] in by_id]
    category=request.data.get('category')
    category=int(category) if str(category).isdigit() else None
    suggestion={'title':(' & '.join(t.title() for t in tags[:2])+' Study') if tags else 'Photograph study','description':('Visual cues include '+', '.join(tags)+'. Review and edit these AI-assisted tags before publication.') if tags else 'Add a description of the subject and setting.','price':suggested_price(category,metrics['overall'],metrics['megapixels'])}
    return Response({'quality':metrics,'tags':tags,'suggestion':suggestion,'duplicates':matches,'width':image.width,'height':image.height,'ai_available':vector is not None})

@api_view(['GET'])
@permission_classes([AllowAny])
def map_photos(request):
    from .views import photo_data,photo_query_stats
    photos=photo_query_stats(Photo.objects.filter(status='approved',latitude__isnull=False,longitude__isnull=False))
    return Response([photo_data(p) for p in photos])

@api_view(['POST'])
def record_view(request,pk):
    from django.shortcuts import get_object_or_404
    p=get_object_or_404(Photo,pk=pk,status='approved')
    if getattr(getattr(request.user,'profile',None),'personalization',True):
        view,created=PhotoView.objects.get_or_create(user=request.user,photo=p)
        if not created:PhotoView.objects.filter(pk=view.pk).update(count=F('count')+1,viewed_at=timezone.now())
    return Response(status=204)

@api_view(['GET','DELETE'])
def recent(request):
    from .views import photo_data,photo_query_stats
    if request.method=='DELETE':PhotoView.objects.filter(user=request.user).delete();return Response(status=204)
    ids=list(PhotoView.objects.filter(user=request.user,photo__status='approved').order_by('-viewed_at').values_list('photo_id',flat=True)[:20])
    details=photo_query_stats(Photo.objects.filter(pk__in=ids,status='approved')).in_bulk()
    return Response([photo_data(details[pk]) for pk in ids if pk in details])

@api_view(['GET'])
@permission_classes([AllowAny])
def recommendations(request):
    from .views import photo_data,photo_query_stats
    personalized=request.user.is_authenticated and getattr(getattr(request.user,'profile',None),'personalization',True)
    weights=Counter();bought=set();follows=set()
    if personalized:
        for v in PhotoView.objects.filter(user=request.user).order_by('-viewed_at')[:30]:weights[v.photo_id]+=min(v.count,4)
        for pk in Wishlist.objects.filter(user=request.user).values_list('photo_id',flat=True):weights[pk]+=5
        bought=set(OrderItem.objects.filter(order__customer=request.user,order__status='paid').values_list('photo_id',flat=True))
        for pk in bought:weights[pk]+=8
        follows=set(Follow.objects.filter(follower=request.user).values_list('creator_id',flat=True))
    interest_photos=Photo.objects.filter(pk__in=weights.keys(),status='approved').only('id','category_id','embedding') if weights else Photo.objects.none()
    interests=[(p,weights[p.id]) for p in interest_photos]
    if not interests and not follows:
        ranked_ids=list(Photo.objects.filter(status='approved').annotate(sales_count=Count('orderitem',filter=Q(orderitem__order__status='paid'))).order_by('-sales_count','-id').values_list('id',flat=True)[:12])
        details=photo_query_stats(Photo.objects.filter(pk__in=ranked_ids)).in_bulk()
        ordered=[details[pk] for pk in ranked_ids if pk in details]
        return Response({'personalized':False,'results':[photo_data(p) for p in ordered],'reason':'Popular approved photographs'})
    photos=list(Photo.objects.filter(status='approved').only('id','owner_id','category_id','embedding').annotate(sales_count=Count('orderitem',filter=Q(orderitem__order__status='paid'))))
    def score(p):
        popular=math.log1p(p.sales_count)*.15
        if not interests and not follows:return popular+p.id*.000001
        similar=max((max(0,cosine(p.embedding,x.embedding))*min(1,w/5) for x,w in interests if x.id!=p.id),default=0)
        category=max((min(1,w/8)*.25 for x,w in interests if x.category_id==p.category_id),default=0)
        return similar+category+(.45 if p.owner_id in follows else 0)+popular
    ranked=sorted([p for p in photos if p.id not in bought],key=score,reverse=True)[:12]
    ranked_ids=[p.id for p in ranked]
    details=photo_query_stats(Photo.objects.filter(pk__in=ranked_ids)).in_bulk()
    ordered=[details[pk] for pk in ranked_ids if pk in details]
    return Response({'personalized':bool(personalized and (interests or follows)),'results':[photo_data(p) for p in ordered],'reason':'Based on your views, wishlist, purchases and followed creators' if personalized and (interests or follows) else 'Popular approved photographs'})
