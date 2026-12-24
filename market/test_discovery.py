import io,tempfile
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4
from pathlib import Path
from unittest import skipUnless
import numpy as np
from PIL import Image
from django.conf import settings
from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase,override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from .models import Category,Photo,Profile,PhotoView,Order,Competition,CompetitionEntry,CompetitionVote,PhotographyService,Booking,Collection,MembershipPurchase,RiskEvent,PhotoRequest
from .ai import available,image_embedding
from .discovery import read_image,dhash,quality,translate_query,matches_for

@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',ALLOW_SIMULATED_PAYMENTS=True)
class DiscoveryCommunityTests(TestCase):
    def setUp(self):
        self.media=tempfile.TemporaryDirectory();self.addCleanup(self.media.cleanup)
        override=override_settings(MEDIA_ROOT=self.media.name);override.enable();self.addCleanup(override.disable)
        self.client=APIClient();self.creator=self.user('creator','photographer');self.artist=self.user('artist','photographer');self.buyer=self.user('buyer','customer');self.admin=self.user('admin','customer',True)
        self.nature=Category.objects.create(name='Nature');self.city=Category.objects.create(name='Architecture')
        self.forest=self.photo(self.creator,'Green forest',self.nature,[1.,0.]);self.mountain=self.photo(self.creator,'Mountain trail',self.nature,[.97,.24]);self.building=self.photo(self.artist,'Concrete tower',self.city,[0.,1.])

    def user(self,name,role,staff=False):
        u=User.objects.create_user(username=name+'@example.test',email=name+'@example.test',password='TestPassword!2026',is_staff=staff);Profile.objects.create(user=u,role=role,display_name=name,email_verified=True);return u

    def photo(self,owner,title,category,vector):
        buf=io.BytesIO();Image.new('RGB',(400,300),'green').save(buf,format='JPEG');raw=buf.getvalue()
        return Photo.objects.create(owner=owner,category=category,title=title,description='Demo '+title,price=Decimal('100'),original=ContentFile(raw,name='sample.jpg'),preview=ContentFile(raw,name='sample-preview.jpg'),width=400,height=300,status='approved',rights_confirmed=True,embedding=vector+[0.]*(512-len(vector)),location_name='Example place',latitude=Decimal('19.07'),longitude=Decimal('72.87'))

    def test_image_quality_hash_and_hindi_query(self):
        raw=Path(settings.BASE_DIR)/'demo_assets'/'leopard.jpg';upload=SimpleUploadedFile('reference.jpg',raw.read_bytes());img,digest=read_image(upload);metrics=quality(img)
        self.assertTrue(0<=metrics['overall']<=100);self.assertGreater(metrics['sharpness'],0);self.assertEqual(len(dhash(img)),16)
        self.forest.file_hash=digest;self.forest.perceptual_hash=dhash(img);self.forest.save(update_fields=['file_hash','perceptual_hash'])
        m=matches_for(digest,dhash(img),[],[self.forest]);self.assertEqual(m[0]['kind'],'exact')
        self.assertIn('snow leopard',translate_query('हिम तेंदुआ बर्फ में'))
        self.client.force_login(self.creator);r=self.client.post('/api/discovery/analyze',{'image':SimpleUploadedFile('reference.jpg',raw.read_bytes()),'category':self.nature.id},format='multipart');self.assertEqual(r.status_code,200,r.data);self.assertEqual(r.data['duplicates'][0]['kind'],'exact');self.assertIn('price',r.data['suggestion'])

    @skipUnless(available(),'Local CLIP model files required')
    def test_actual_reverse_image_retrieval(self):
        root=Path(settings.BASE_DIR)/'demo_assets'
        for photo,name in [(self.forest,'leopard.jpg'),(self.building,'coast.jpg')]:
            with Image.open(root/name) as img:photo.embedding=image_embedding(img).tolist()
            photo.save(update_fields=['embedding'])
        reply=self.client.post('/api/discovery/reverse',{'image':SimpleUploadedFile('query.jpg',(root/'leopard.jpg').read_bytes())},format='multipart');self.assertEqual(reply.status_code,200,reply.data);self.assertEqual(reply.data['results'][0]['id'],self.forest.id);self.assertGreater(reply.data['results'][0]['similarity'],99)

    def test_map_recommendation_follow_and_privacy(self):
        self.building.status='pending';self.building.save(update_fields=['status']);self.assertEqual(len(self.client.get('/api/discovery/map').data),2)
        self.building.status='approved';self.building.save(update_fields=['status']);self.client.force_login(self.buyer)
        self.client.post('/api/wishlist',{'photo_id':self.forest.id},format='json');self.assertEqual(self.client.post(f'/api/photos/{self.forest.id}/view',{},format='json').status_code,204)
        self.client.post(f'/api/creators/{self.creator.id}/follow',{},format='json')
        response=self.client.get('/api/discovery/recommendations');self.assertTrue(response.data['personalized']);ids=[p['id'] for p in response.data['results']];self.assertLess(ids.index(self.mountain.id),ids.index(self.building.id));self.assertEqual(len(self.client.get('/api/discovery/recent').data),1)
        profile=self.buyer.profile;profile.personalization=False;profile.save(update_fields=['personalization']);self.client.post(f'/api/photos/{self.building.id}/view',{},format='json');self.assertFalse(self.client.get('/api/discovery/recommendations').data['personalized']);self.assertEqual(PhotoView.objects.filter(user=self.buyer).count(),1)
        self.assertEqual(self.client.delete('/api/discovery/recent').status_code,204);self.assertEqual(PhotoView.objects.count(),0)

    def test_collections_contest_and_verified_profile(self):
        self.client.force_login(self.creator);r=self.client.post('/api/collections',{'title':'Mood board','public':False},format='json');cid=r.data['id'];self.client.post(f'/api/collections/{cid}/items',{'photo_id':self.forest.id},format='json')
        self.client.force_login(self.buyer);self.assertEqual(self.client.get(f'/api/collections/{cid}').status_code,404)
        self.client.force_login(self.creator);self.assertEqual(self.client.patch(f'/api/collections/{cid}',{'title':'Public album','public':True},format='json').status_code,200)
        self.assertEqual(self.client.get(f'/api/creators/{self.creator.id}').data['collections'][0]['count'],1)
        self.client.post('/api/creator-verification/request',{'note':'Portfolio ownership demo'},format='json');self.client.force_login(self.admin);self.assertEqual(self.client.post(f'/api/creator-verification/{self.creator.id}/decision',{'decision':'verified','note':'Demo reviewed'},format='json').status_code,204)
        c=Competition.objects.create(title='Test contest',description='Nature',starts_at=timezone.now()-timedelta(days=1),ends_at=timezone.now()+timedelta(days=1));self.client.force_login(self.creator);r=self.client.post(f'/api/competitions/{c.id}/enter',{'photo_id':self.forest.id},format='json');self.assertEqual(r.status_code,200);entry=r.data['entries'][0]['id'];self.assertEqual(self.client.post(f'/api/competitions/{c.id}/vote',{'entry_id':entry},format='json').status_code,400)
        self.client.force_login(self.buyer);self.assertEqual(self.client.post(f'/api/competitions/{c.id}/vote',{'entry_id':entry},format='json').status_code,200);self.assertEqual(CompetitionVote.objects.count(),1)

    def test_services_booking_and_photo_briefs(self):
        self.client.force_login(self.creator);r=self.client.post('/api/services',{'title':'Portrait session','description':'Demo service','price':'1000','duration_minutes':60},format='json');self.assertEqual(r.status_code,201);sid=r.data['id']
        self.client.force_login(self.buyer);date=timezone.now()+timedelta(days=2);booking=self.client.post('/api/bookings',{'service_id':sid,'scheduled_at':date.isoformat()},format='json');self.assertEqual(booking.status_code,201);bid=booking.data['id'];self.assertEqual(self.client.post('/api/bookings',{'service_id':sid,'scheduled_at':(date+timedelta(minutes=30)).isoformat()},format='json').status_code,400)
        brief=self.client.post('/api/photo-requests',{'title':'Green landscape','brief':'Need a forest image','budget':'150'},format='json');self.assertEqual(brief.status_code,201);rid=brief.data['id']
        self.client.force_login(self.creator);self.assertEqual(self.client.post(f'/api/bookings/{bid}/decision',{'decision':'confirmed'},format='json').data['status'],'confirmed')
        r=self.client.post(f'/api/photo-requests/{rid}/respond',{'photo_id':self.forest.id,'message':'Suggested image'},format='json');response=r.data['responses'][0]['id'];self.client.force_login(self.buyer);self.assertEqual(self.client.post(f'/api/photo-requests/{rid}/close',{'response_id':response},format='json').data['status'],'closed')

    def test_membership_enterprise_and_risk_report(self):
        self.client.force_login(self.buyer);ref=str(uuid4());r=self.client.post('/api/membership',{'plan':'plus','event_ref':ref},format='json');self.assertEqual(r.data['active']['discount'],10);self.client.post('/api/membership',{'plan':'plus','event_ref':ref},format='json');self.assertEqual(MembershipPurchase.objects.count(),1)
        self.client.post('/api/cart/items',{'photo_id':self.forest.id,'license_kind':'enterprise'},format='json');r=self.client.post('/api/orders',{},format='json');self.assertEqual(r.status_code,201,r.data);order=Order.objects.get(pk=r.data['id']);self.assertEqual(order.total,Decimal('450.00'))
        for _ in range(3):self.client.post('/api/payments/events',{'order_id':order.id,'event_ref':str(uuid4()),'outcome':'failed'},format='json')
        self.assertEqual(RiskEvent.objects.count(),1);self.client.force_login(self.admin);r=self.client.get('/api/analytics/report?days=30');self.assertEqual(r.status_code,200);self.assertIn(b'450.00',r.content);risk=RiskEvent.objects.get();self.assertEqual(self.client.post(f'/api/risk-events/{risk.id}/resolve',{'note':'Reviewed'},format='json').status_code,204)
