import base64
import io
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs,urlparse
from uuid import uuid4
from unittest.mock import patch
from PIL import Image
from django.conf import settings
from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase,override_settings
from tempfile import TemporaryDirectory
from rest_framework.test import APIClient
from .models import Category,Photo,Profile,Order,OrderItem,MarketplaceRequest,CreatorPost,GiftCard,AffiliateCommission,ExternalIdentity

@override_settings(ALLOW_SIMULATED_PAYMENTS=True,REQUIRE_VERIFIED_EMAIL=False,EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class RemainingTests(TestCase):
    def setUp(self):
        self.client=APIClient();self.media=TemporaryDirectory();self.addCleanup(self.media.cleanup)
        cfg=override_settings(MEDIA_ROOT=self.media.name);cfg.enable();self.addCleanup(cfg.disable)
        self.admin=User.objects.create_user('admin',is_staff=True)
        self.buyer=User.objects.create_user('buyer',email='buyer@example.test')
        self.creator=User.objects.create_user('creator',email='creator@example.test')
        Profile.objects.create(user=self.creator,display_name='Creator',role='photographer')
        raw=(Path(settings.BASE_DIR)/'demo_assets'/'leopard.jpg').read_bytes();self.raw=raw
        self.photo=Photo.objects.create(owner=self.creator,category=Category.objects.create(name='Wildlife'),title='Photograph',description='Sample',price=100,width=100,height=100,status='approved',original=ContentFile(raw,name='test.jpg'),preview=ContentFile(raw,name='preview.jpg'))

    def pay(self,order):
        response=self.client.post('/api/payments/events',{'order_id':order,'event_ref':str(uuid4()),'outcome':'success'},format='json')
        self.assertEqual(response.status_code,200,response.data)

    def test_gift_purchase_redemption_and_affiliate_commission(self):
        self.client.force_login(self.creator)
        ref=self.client.get('/api/remaining/affiliates').data['code']
        gift=self.client.post('/api/remaining/gifts',{'recipient':self.buyer.email,'amount':'200'},format='json');self.assertEqual(gift.status_code,201,gift.data)
        self.assertIsNone(gift.data['code']);self.pay(gift.data['order']);card=GiftCard.objects.get()
        self.client.force_login(self.buyer)
        self.assertEqual(self.client.post('/api/remaining/affiliates',{'code':ref},format='json').status_code,200)
        order=Order.objects.create(customer=self.buyer,total=100,subtotal=100)
        OrderItem.objects.create(order=order,photo=self.photo,title_snapshot='Photograph',price_snapshot=100,license_snapshot='Standard',fee_snapshot=15)
        body={'order':order.id,'code':str(card.code)}
        for _ in range(2):
            result=self.client.post('/api/remaining/gifts/redeem',body,format='json');self.assertEqual(result.status_code,200,result.data)
        card.refresh_from_db();self.assertEqual(card.balance,Decimal('100'));self.assertEqual(AffiliateCommission.objects.get().amount,Decimal('5'))
        self.client.force_login(self.admin);r=self.client.post(f'/api/remaining/affiliates/{AffiliateCommission.objects.get().pk}/settle',{},format='json');self.assertEqual(r.data['status'],'settled')

    def test_fulfillment_quote_checkout_and_tracking(self):
        request=MarketplaceRequest.objects.create(customer=self.buyer,photo=self.photo,kind='print',details='A3 print')
        self.client.force_login(self.admin)
        quote=self.client.post('/api/remaining/fulfillment',{'request':request.pk,'quote':'300'},format='json');self.assertEqual(quote.status_code,201,quote.data);url=f"/api/remaining/fulfillment/{quote.data['id']}"
        self.client.force_login(self.creator);self.assertEqual(self.client.get('/api/remaining/fulfillment').data,[])
        self.client.force_login(self.buyer);r=self.client.post(url,{'action':'accept','address':'123 Demo Street'},format='json');self.assertEqual(r.status_code,200,r.data);self.pay(r.data['order'])
        self.client.force_login(self.admin)
        for state in ('processing','shipped','delivered'):
            r=self.client.post(url,{'action':state,'tracking':'DEMO123'},format='json');self.assertEqual(r.data['status'],state)
        self.assertEqual(self.client.get('/api/remaining/audit').data[0]['action'],'fulfillment delivered')

    def test_workshops_comments_and_badges(self):
        post=CreatorPost.objects.create(author=self.creator,kind='workshop',title='Portrait lighting',body='Live class')
        workshop=f'/api/remaining/posts/{post.pk}/workshop'
        self.client.force_login(self.creator);r=self.client.post(workshop,{'starts_at':'2030-01-01T12:00:00Z','url':'https://meet.example.test/demo'},format='json');self.assertEqual(r.status_code,200,r.data)
        self.client.force_login(self.buyer);self.assertEqual(self.client.get(workshop).status_code,403)
        post.participants.add(self.buyer);self.assertEqual(self.client.get(workshop).status_code,200)
        self.client.post(f'/api/remaining/posts/{post.pk}/comments',{'body':'Great workshop'},format='json')
        self.assertEqual(self.client.get('/api/remaining/achievements').data[0]['label'],'Community member')

    @override_settings(GOOGLE_CLIENT_ID='mock-id',GOOGLE_CLIENT_SECRET='mock-secret',GOOGLE_VISION_API_KEY='mock-vision')
    def test_google_oauth_and_web_detection_contracts(self):
        init=self.client.get('/api/auth/google/start');state=parse_qs(urlparse(init.url).query)['state'][0]
        with patch('market.integrations.request_json',side_effect=[{'access_token':'mock'},{'sub':'google-1','email':'new@example.test','email_verified':True,'name':'Google User'}]):
            response=self.client.get('/api/auth/google/callback',{'state':state,'code':'mock'});self.assertEqual(response.status_code,302)
        self.assertTrue(ExternalIdentity.objects.filter(subject='google-1').exists())
        self.client.force_login(self.creator)
        with patch('market.integrations.request_json',return_value={'responses':[{'webDetection':{'pagesWithMatchingImages':[{'url':'https://example.test/source'}]}}]}) as external:
            for _ in range(2):
                r=self.client.post('/api/remaining/web-monitors',{'photo':self.photo.pk,'enabled':True,'scan':True},format='json');self.assertEqual(r.status_code,200,r.data);self.assertEqual(len(r.data['matches']),1)
            self.assertEqual(external.call_count,2)
        self.client.force_login(self.buyer);self.assertEqual(self.client.get('/api/remaining/web-monitors').status_code,403)

    def test_real_neural_inference(self):
        for mode in ('neural_background','neural_upscale'):
            r=self.client.post('/api/creative/enhance',{'image':SimpleUploadedFile('photo.jpg',self.raw),'mode':mode},format='multipart');self.assertEqual(r.status_code,200,r.data)
            original=Image.open(io.BytesIO(base64.b64decode(r.data['before'].split(',')[1])))
            result=Image.open(io.BytesIO(base64.b64decode(r.data['after'].split(',')[1])))
            if mode=='neural_background':
                self.assertEqual(result.mode,'RGBA');self.assertLess(result.getchannel('A').getextrema()[0],255)
            else:self.assertEqual(result.size,(original.width*3,original.height*3))

