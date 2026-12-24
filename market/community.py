"""Creator communities, collections, contests, services and purchase briefs."""
from datetime import timedelta
from decimal import Decimal
from uuid import UUID
from django.contrib.auth.models import User
from django.db import transaction, IntegrityError
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from django.conf import settings
from rest_framework.decorators import api_view,permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.exceptions import ValidationError, PermissionDenied
from .models import Profile,Photo,Follow,Collection,CollectionItem,Competition,CompetitionEntry,CompetitionVote,PhotographyService,Booking,MembershipPurchase,PhotoRequest,RequestResponse

PLANS={'plus':{'label':'Explorer Plus','price':Decimal('299.00'),'discount':10},'pro':{'label':'Creator Pro','price':Decimal('599.00'),'discount':15}}

def membership_current(user):
    if not user.is_authenticated:return None
    return MembershipPurchase.objects.filter(user=user,ends_at__gt=timezone.now(),starts_at__lte=timezone.now()).order_by('-ends_at').first()

def membership_discount(user):
    m=membership_current(user)
    return PLANS[m.plan]['discount'] if m else 0

@api_view(['GET','POST','DELETE'])
def follow(request,pk):
    creator=get_object_or_404(Profile,user_id=pk,role='photographer').user
    if creator.id==request.user.id:raise ValidationError({'detail':'You cannot follow your own profile.'})
    if request.method=='POST':Follow.objects.get_or_create(follower=request.user,creator=creator)
    if request.method=='DELETE':Follow.objects.filter(follower=request.user,creator=creator).delete()
    return Response({'following':Follow.objects.filter(follower=request.user,creator=creator).exists(),'followers':Follow.objects.filter(creator=creator).count()})

@api_view(['GET'])
def following(request):
    return Response(list(Follow.objects.filter(follower=request.user).values_list('creator_id',flat=True)))

def collection_data(c,include_items=False):
    from .views import photo_data
    photos=Photo.objects.filter(collectionitem__collection=c,status='approved').select_related('owner','category')
    result={'id':c.pk,'title':c.title,'description':c.description,'public':c.public,'owner_id':c.owner_id,'count':photos.count(),'cover':f'/api/photos/{photos.first().id}/preview' if photos.exists() else None}
    if include_items:result['photos']=[photo_data(p) for p in photos]
    return result

@api_view(['GET','POST'])
def collections(request):
    from .views import text_field
    if request.method=='POST':
        title=text_field(request.data,'title',120)
        try: c=Collection.objects.create(owner=request.user,title=title,description=str(request.data.get('description',''))[:2000],public=request.data.get('public') is True)
        except IntegrityError:raise ValidationError({'title':'A collection with this title already exists.'})
        return Response(collection_data(c,True),status=201)
    return Response([collection_data(c) for c in Collection.objects.filter(owner=request.user).order_by('-created_at')])

@api_view(['GET','PATCH','DELETE'])
@permission_classes([AllowAny])
def collection_detail(request,pk):
    from .views import text_field
    qs=Collection.objects.all()
    qs=qs.filter(Q(public=True)|Q(owner=request.user)) if request.user.is_authenticated else qs.filter(public=True)
    c=get_object_or_404(qs,pk=pk)
    if request.method!='GET' and c.owner_id!=getattr(request.user,'id',None):raise PermissionDenied('Only the collection owner may change it.')
    if request.method=='DELETE':c.delete();return Response(status=204)
    if request.method=='PATCH':
        c.title=text_field(request.data,'title',120);c.description=str(request.data.get('description',''))[:2000];c.public=request.data.get('public') is True
        try:c.save()
        except IntegrityError:raise ValidationError({'title':'A collection with this title already exists.'})
    return Response(collection_data(c,True))

@api_view(['POST'])
def collection_add(request,pk):
    from .views import id_field
    c=get_object_or_404(Collection,pk=pk,owner=request.user);p=get_object_or_404(Photo,pk=id_field(request.data,'photo_id'),status='approved')
    CollectionItem.objects.get_or_create(collection=c,photo=p);return Response(collection_data(c,True))

@api_view(['DELETE'])
def collection_remove(request,pk,photo):
    c=get_object_or_404(Collection,pk=pk,owner=request.user);CollectionItem.objects.filter(collection=c,photo_id=photo).delete();return Response(status=204)

def competition_open(c):return c.active and c.starts_at<=timezone.now()<c.ends_at

def competition_data(c,user):
    from .views import photo_data
    entries=c.entries.filter(photo__status='approved').select_related('photo','photo__owner','photo__category').annotate(vote_count=Count('votes')).order_by('-vote_count','created_at')
    vote=CompetitionVote.objects.filter(competition=c,voter=user).first() if user.is_authenticated else None
    return {'id':c.pk,'title':c.title,'description':c.description,'open':competition_open(c),'starts_at':c.starts_at,'ends_at':c.ends_at,'entries':[{'id':e.pk,'photo':photo_data(e.photo),'votes':e.vote_count,'creator_id':e.creator_id} for e in entries],'voted_entry':vote.entry_id if vote else None}

@api_view(['GET','POST'])
@permission_classes([AllowAny])
def competitions(request):
    from .views import require_role,text_field
    if request.method=='POST':
        if not request.user.is_authenticated:raise PermissionDenied('Sign in first.')
        require_role(request,'admin')
        try: days=int(str(request.data.get('days',30)))
        except ValueError:raise ValidationError({'days':'Enter duration in days.'})
        if not 1<=days<=365:raise ValidationError({'days':'Choose 1 to 365 days.'})
        c=Competition.objects.create(title=text_field(request.data,'title',120),description=text_field(request.data,'description',2000),starts_at=timezone.now(),ends_at=timezone.now()+timedelta(days=days))
        return Response(competition_data(c,request.user),status=201)
    return Response([competition_data(c,request.user) for c in Competition.objects.filter(active=True).order_by('-starts_at')])

@api_view(['POST'])
def enter_competition(request,pk):
    from .views import require_role,id_field
    require_role(request,'photographer')
    c=get_object_or_404(Competition,pk=pk,active=True)
    if not competition_open(c):raise ValidationError({'detail':'This competition is closed.'})
    photo=get_object_or_404(Photo,pk=id_field(request.data,'photo_id'),owner=request.user,status='approved')
    entry,created=CompetitionEntry.objects.get_or_create(competition=c,creator=request.user,defaults={'photo':photo})
    if not created and entry.photo_id!=photo.id:raise ValidationError({'detail':'You already submitted an entry.'})
    return Response(competition_data(c,request.user))

@api_view(['POST'])
def vote_competition(request,pk):
    from .views import id_field
    c=get_object_or_404(Competition,pk=pk,active=True)
    if not competition_open(c):raise ValidationError({'detail':'This competition is closed.'})
    e=get_object_or_404(CompetitionEntry,pk=id_field(request.data,'entry_id'),competition=c,photo__status='approved')
    if e.creator_id==request.user.id:raise ValidationError({'detail':'You cannot vote for your own entry.'})
    CompetitionVote.objects.update_or_create(competition=c,voter=request.user,defaults={'entry':e});return Response(competition_data(c,request.user))

def service_data(s):
    return {'id':s.pk,'creator_id':s.creator_id,'creator':getattr(getattr(s.creator,'profile',None),'display_name','Photographer'),'title':s.title,'description':s.description,'price':str(s.price),'duration_minutes':s.duration_minutes,'location':s.location,'active':s.active}

@api_view(['GET','POST'])
@permission_classes([AllowAny])
def services(request):
    from .views import require_role,text_field,price_field
    if request.method=='POST':
        if not request.user.is_authenticated:raise PermissionDenied('Sign in first.')
        require_role(request,'photographer')
        try:duration=int(str(request.data.get('duration_minutes',60)))
        except ValueError:raise ValidationError({'duration_minutes':'Enter a valid duration.'})
        if not 15<=duration<=720:raise ValidationError({'duration_minutes':'Choose 15 to 720 minutes.'})
        s=PhotographyService.objects.create(creator=request.user,title=text_field(request.data,'title',120),description=text_field(request.data,'description',2000),price=price_field(request.data.get('price')),duration_minutes=duration,location=str(request.data.get('location',''))[:120]);return Response(service_data(s),status=201)
    qs=PhotographyService.objects.filter(active=True).select_related('creator')
    return Response([service_data(s) for s in qs])

@api_view(['POST'])
def service_withdraw(request,pk):
    s=get_object_or_404(PhotographyService,pk=pk,creator=request.user);s.active=False;s.save(update_fields=['active']);return Response(status=204)

def booking_data(b):
    return {'id':b.pk,'service':b.service.title,'service_id':b.service_id,'creator_id':b.service.creator_id,'customer_id':b.customer_id,'scheduled_at':b.scheduled_at,'duration_minutes':b.duration_snapshot,'price':str(b.price_snapshot),'message':b.message,'status':b.status}

@api_view(['GET','POST'])
def bookings(request):
    from .views import id_field
    if request.method=='POST':
        s=get_object_or_404(PhotographyService,pk=id_field(request.data,'service_id'),active=True)
        if s.creator_id==request.user.id:raise ValidationError({'detail':'You cannot book your own service.'})
        try:date=parse_datetime(str(request.data.get('scheduled_at','')))
        except ValueError:date=None
        if not date:raise ValidationError({'scheduled_at':'Choose a valid date and time.'})
        if timezone.is_naive(date):date=timezone.make_aware(date)
        if date<=timezone.now():raise ValidationError({'scheduled_at':'Choose a future date and time.'})
        with transaction.atomic():
            User.objects.select_for_update().get(pk=s.creator_id)
            end=date+timedelta(minutes=s.duration_minutes)
            for b in Booking.objects.filter(service__creator=s.creator,status__in=['pending','confirmed'],scheduled_at__lt=end):
                if b.scheduled_at+timedelta(minutes=b.duration_snapshot)>date:raise ValidationError({'scheduled_at':'The photographer already has a booking during this period.'})
            b=Booking.objects.create(service=s,customer=request.user,scheduled_at=date,price_snapshot=s.price,duration_snapshot=s.duration_minutes,message=str(request.data.get('message',''))[:1000]);return Response(booking_data(b),status=201)
    return Response([booking_data(b) for b in Booking.objects.filter(Q(customer=request.user)|Q(service__creator=request.user)).select_related('service').order_by('-created_at')])

@api_view(['POST'])
def booking_decision(request,pk):
    with transaction.atomic():
        b=get_object_or_404(Booking.objects.select_for_update().filter(Q(customer=request.user)|Q(service__creator=request.user)),pk=pk)
        decision=request.data.get('decision')
        if decision in ('confirmed','declined') and b.service.creator_id==request.user.id and b.status=='pending' and b.scheduled_at>timezone.now():b.status=decision
        elif decision=='cancelled' and b.customer_id==request.user.id and b.status in ('pending','confirmed') and b.scheduled_at>timezone.now():b.status='cancelled'
        else:raise ValidationError({'detail':'This booking cannot be changed in that way.'})
        b.save(update_fields=['status']);return Response(booking_data(b))

@api_view(['GET','POST'])
def membership(request):
    if request.method=='POST':
        if not settings.ALLOW_SIMULATED_PAYMENTS:raise PermissionDenied('Membership demo purchases are disabled.')
        plan=request.data.get('plan')
        if plan not in PLANS:raise ValidationError({'plan':'Choose a valid plan.'})
        try:event=UUID(str(request.data.get('event_ref','')))
        except ValueError:raise ValidationError({'event_ref':'Supply an event UUID.'})
        with transaction.atomic():
            User.objects.select_for_update().get(pk=request.user.id)
            existing=MembershipPurchase.objects.filter(event_ref=event).first()
            if existing and existing.user_id!=request.user.id:raise ValidationError({'event_ref':'Event already used.'})
            if not existing:
                now=timezone.now();latest=MembershipPurchase.objects.filter(user=request.user,ends_at__gt=now).order_by('-ends_at').first()
                if latest and latest.plan!=plan:raise ValidationError({'plan':'Wait until your current plan expires before changing plans.'})
                start=latest.ends_at if latest else now
                MembershipPurchase.objects.create(user=request.user,event_ref=event,plan=plan,price=PLANS[plan]['price'],starts_at=start,ends_at=start+timedelta(days=30))
    current=membership_current(request.user)
    last=MembershipPurchase.objects.filter(user=request.user,ends_at__gt=timezone.now()).order_by('-ends_at').first()
    return Response({'plans':[{'id':k,**v,'price':str(v['price'])} for k,v in PLANS.items()],'active':{'plan':current.plan,'ends_at':last.ends_at,'discount':PLANS[current.plan]['discount']} if current and last else None,'simulated':True})

def request_data(r,user):
    responses=r.responses.select_related('creator','photo')
    if r.customer_id!=user.id and not user.is_staff:responses=responses.filter(creator=user)
    return {'id':r.pk,'customer_id':r.customer_id,'title':r.title,'brief':r.brief,'budget':str(r.budget),'deadline':r.deadline,'status':r.status,'responses':[{'id':x.pk,'creator':getattr(getattr(x.creator,'profile',None),'display_name','Creator'),'photo_id':x.photo_id,'message':x.message,'accepted':x.accepted} for x in responses]}

@api_view(['GET','POST'])
def photo_requests(request):
    from .views import text_field,price_field,role
    if request.method=='POST':
        deadline=None
        if request.data.get('deadline'):
            try:deadline=parse_date(str(request.data['deadline']))
            except ValueError:deadline=None
            if not deadline or deadline<timezone.localdate():raise ValidationError({'deadline':'Choose a valid future date.'})
        r=PhotoRequest.objects.create(customer=request.user,title=text_field(request.data,'title',120),brief=text_field(request.data,'brief',2000),budget=price_field(request.data.get('budget')),deadline=deadline)
        return Response(request_data(r,request.user),status=201)
    qs=PhotoRequest.objects.filter(customer=request.user)
    if role(request.user)=='photographer':qs=PhotoRequest.objects.filter(Q(customer=request.user)|Q(status='open')|Q(responses__creator=request.user)).distinct()
    if request.user.is_staff:qs=PhotoRequest.objects.all()
    return Response([request_data(r,request.user) for r in qs.order_by('-created_at')])

@api_view(['POST'])
def request_response(request,pk):
    from .views import require_role,text_field,id_field
    require_role(request,'photographer')
    r=get_object_or_404(PhotoRequest,pk=pk,status='open')
    if r.customer_id==request.user.id:raise ValidationError({'detail':'Cannot respond to your own brief.'})
    if r.deadline and r.deadline<timezone.localdate():raise ValidationError({'detail':'This brief has expired.'})
    photo=get_object_or_404(Photo,pk=id_field(request.data,'photo_id'),owner=request.user,status='approved') if request.data.get('photo_id') else None
    RequestResponse.objects.update_or_create(request=r,creator=request.user,defaults={'photo':photo,'message':text_field(request.data,'message',2000)});return Response(request_data(r,request.user))

@api_view(['POST'])
def close_request(request,pk):
    from .views import id_field
    with transaction.atomic():
        r=get_object_or_404(PhotoRequest.objects.select_for_update(),pk=pk,customer=request.user,status='open')
        if request.data.get('response_id'):
            response=get_object_or_404(RequestResponse,pk=id_field(request.data,'response_id'),request=r);response.accepted=True;response.save(update_fields=['accepted'])
        r.status='closed';r.save(update_fields=['status'])
    return Response(request_data(r,request.user))
