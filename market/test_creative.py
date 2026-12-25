import io
from datetime import timedelta
from decimal import Decimal
from tempfile import TemporaryDirectory
from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from .models import Photo, Profile, Category, Auction, Order
from .discovery import read_image,dhash
from .ai import image_embedding,available
from .tests.image_factory import jpeg_fixture

class CreativeFeatureTests(TransactionTestCase):
    def setUp(self):
        self.media=TemporaryDirectory();self.addCleanup(self.media.cleanup)
        setting=override_settings(MEDIA_ROOT=self.media.name);setting.enable();self.addCleanup(setting.disable)
        self.client=APIClient()
        self.seller=self.user('seller','photographer');self.buyer=self.user('buyer','customer');self.other=self.user('other','customer')
        self.raw=jpeg_fixture('forest')
        image,digest=read_image(self.upload())
        self.photo=Photo.objects.create(owner=self.seller,category=Category.objects.create(name='Wildlife'),title='Snow leopard',description='Mountain wildlife',price=Decimal('100'),original=ContentFile(self.raw,name='photo.jpg'),preview=ContentFile(self.raw,name='preview.jpg'),width=image.width,height=image.height,status='approved',file_hash=digest,perceptual_hash=dhash(image),embedding=image_embedding(image).tolist() if available() else [])
    def user(self,username,role):
        u=User.objects.create_user(username=username,email=username+'@example.test');Profile.objects.create(user=u,role=role,display_name=username,email_verified=True);return u
    def upload(self):return SimpleUploadedFile('photo.jpg',self.raw,content_type='image/jpeg')
    def test_image_lab_and_shopping(self):
        for mode in ('auto','upscale','background'):
            r=self.client.post('/api/creative/enhance',{'image':self.upload(),'mode':mode},format='multipart');self.assertEqual(r.status_code,200,r.data);self.assertTrue(r.data['after'].startswith('data:image/'))
        r=self.client.post('/api/creative/assistant',{'query':'snow leopard','budget':'110'},format='json');self.assertEqual(r.data['results'][0]['id'],self.photo.id)
    def test_copyright_exact_and_private_history(self):
        self.client.force_login(self.seller)
        r=self.client.post('/api/creative/copyright',{'image':self.upload(),'source_url':'https://example.test/photo'},format='multipart');self.assertEqual(r.status_code,200,r.data);self.assertEqual(r.data['matches'][0]['kind'],'exact');self.assertEqual(len(r.data['history']),1)
        self.client.force_login(self.other);self.assertEqual(self.client.get('/api/creative/copyright').status_code,403)
    def test_auction_bids_and_winner_checkout(self):
        self.client.force_login(self.seller)
        r=self.client.post('/api/creative/auctions',{'photo':self.photo.id,'minimum':'100','hours':24},format='json');self.assertEqual(r.status_code,201,r.data);aid=r.data['id']
        self.assertEqual(self.client.post(f'/api/creative/auctions/{aid}',{'amount':'120'},format='json').status_code,400)
        self.client.force_login(self.buyer);self.assertEqual(self.client.post(f'/api/creative/auctions/{aid}',{'amount':'120'},format='json').status_code,200)
        self.client.force_login(self.other);self.assertEqual(self.client.post(f'/api/creative/auctions/{aid}',{'amount':'110'},format='json').status_code,400)
        Auction.objects.filter(pk=aid).update(ends_at=timezone.now()-timedelta(seconds=1))
        self.client.force_login(self.seller);r=self.client.post(f'/api/creative/auctions/{aid}',{'action':'close'},format='json');self.assertEqual(r.status_code,200,r.data);self.assertEqual(Order.objects.get(pk=r.data['winning_order']).customer,self.buyer)
    def test_gallery_and_message_privacy(self):
        self.client.force_login(self.seller);r=self.client.post('/api/creative/galleries',{'title':'Client proof','email':self.buyer.email,'photos':[self.photo.id]},format='json');self.assertEqual(r.status_code,201,r.data);gid=r.data['id']
        self.photo.status='pending';self.photo.save(update_fields=['status'])
        self.client.force_login(self.buyer);self.assertEqual(len(self.client.get('/api/creative/galleries').data),1);preview=self.client.get(f'/api/creative/galleries/{gid}/photos/{self.photo.id}');self.assertEqual(preview.status_code,200);self.assertTrue(b''.join(preview.streaming_content));preview.close()
        self.client.post('/api/creative/messages',{'recipient':self.seller.id,'body':'Hello from buyer'},format='json')
        self.client.force_login(self.other);self.assertEqual(self.client.get('/api/creative/galleries').data,[]);self.assertEqual(self.client.get(f'/api/creative/messages?peer={self.seller.id}').data['thread'],[])
        self.assertEqual(self.client.get(f'/api/creative/galleries/{gid}/photos/{self.photo.id}').status_code,404)
        self.assertEqual(self.client.delete(f'/api/creative/galleries/{gid}').status_code,404)
        self.client.force_login(self.seller);r=self.client.get(f'/api/creative/messages?peer={self.buyer.id}');self.assertEqual(r.data['thread'][0]['body'],'Hello from buyer')
        self.assertEqual(self.client.delete(f'/api/creative/galleries/{gid}').status_code,204)
    def test_creator_network_and_requests(self):
        self.client.force_login(self.seller);r=self.client.post('/api/creative/posts',{'kind':'tutorial','title':'Composition','body':'Use leading lines'},format='json');self.assertEqual(r.status_code,200);pid=r.data[0]['id']
        self.client.force_login(self.buyer);self.assertEqual(self.client.post(f'/api/creative/posts/{pid}/join',{},format='json').data['participants'],1)
        r=self.client.post('/api/creative/requests',{'kind':'print','photo':self.photo.id,'details':'A3 print'},format='json');self.assertEqual(r.data[0]['kind'],'print')

    def test_provenance_and_demand_signals(self):
        r=self.client.post('/api/creative/authenticity',{'image':self.upload()},format='multipart');self.assertEqual(r.status_code,200,r.data);self.assertEqual(len(r.data['sha256']),64);self.assertEqual(r.data['catalog_matches'][0]['kind'],'exact')
        r=self.client.get('/api/creative/demand');self.assertEqual(r.status_code,200,r.data);self.assertEqual(r.data[0]['category'],'Wildlife')
