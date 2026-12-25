import base64, hashlib, hmac, io, struct, tempfile, time
import re
from decimal import Decimal
from unittest import skipUnless
from unittest.mock import patch
from urllib.parse import unquote
from uuid import uuid4
from PIL import Image
from django.contrib.auth.models import User
from django.core import mail
from django.core.files.base import ContentFile
from django.test import TestCase,override_settings
from rest_framework.test import APIClient
from .models import Category,Photo,Profile,Order,License,Payment,Review,Payout,Coupon
from .ai import available,image_embedding,text_embeddings
from .tests.image_factory import jpeg_fixture

@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class UpgradedMarketplaceTests(TestCase):
    def setUp(self):
        self.media=tempfile.TemporaryDirectory();self.addCleanup(self.media.cleanup)
        override=override_settings(MEDIA_ROOT=self.media.name);override.enable();self.addCleanup(override.disable)
        self.client=APIClient()
        self.creator=self.user('artist','photographer');self.buyer=self.user('buyer','customer');self.admin=self.user('admin','customer',True)
        category=Category.objects.create(name='Nature')
        image=io.BytesIO();Image.new('RGB',(400,600),'green').save(image,format='JPEG')
        self.photo=Photo.objects.create(owner=self.creator,category=category,title='Green forest',description='Demo portrait photo',price=Decimal('100.00'),original=ContentFile(image.getvalue(),name='original.jpg'),preview=ContentFile(image.getvalue(),name='preview.jpg'),width=400,height=600,status='approved',rights_confirmed=True,tags=['forest','green'],dominant_color='green')
        Coupon.objects.get_or_create(code='WELCOME10',defaults={'percent':10})

    def user(self,name,role,staff=False):
        u=User.objects.create_user(username=name+'@example.test',email=name+'@example.test',password='TestPassword!2026',is_staff=staff)
        Profile.objects.create(user=u,role=role,display_name=name,email_verified=True)
        return u

    def checkout(self,kind='standard',coupon=''):
        self.client.force_login(self.buyer)
        response=self.client.post('/api/cart/items',{'photo_id':self.photo.id,'license_kind':kind},format='json');self.assertEqual(response.status_code,200,response.data)
        result=self.client.post('/api/orders',{'coupon':coupon},format='json');self.assertEqual(result.status_code,201,result.data);return result.data['id']

    def paid(self,order):
        result=self.client.post('/api/payments/events',{'order_id':order,'event_ref':str(uuid4()),'outcome':'success'},format='json');self.assertEqual(result.status_code,200,result.data);return result

    def test_wishlist_portfolio_filters_and_similar(self):
        self.assertEqual(self.client.get('/api/photos?orientation=portrait&color=green').data['count'],1)
        self.assertEqual(self.client.get('/api/photos?orientation=landscape').data['count'],0)
        self.assertEqual(self.client.get(f'/api/creators/{self.creator.id}').data['photos'][0]['id'],self.photo.id)
        self.client.force_login(self.buyer)
        self.assertEqual(self.client.post('/api/wishlist',{'photo_id':self.photo.id},format='json').data[0]['id'],self.photo.id)
        self.assertEqual(self.client.delete(f'/api/wishlist/{self.photo.id}').status_code,204)
        self.assertEqual(self.client.get('/api/wishlist').data,[])
        self.assertEqual(self.client.post(f'/api/photos/{self.photo.id}/reviews',{'rating':5},format='json').status_code,403)

    def test_license_coupon_invoice_review_earnings_payout_and_signed_link(self):
        order=self.checkout('commercial','WELCOME10');o=Order.objects.get(pk=order)
        self.assertEqual(o.subtotal,Decimal('150.00'));self.assertEqual(o.total,Decimal('135.00'))
        with self.captureOnCommitCallbacks(execute=True):self.paid(order)
        self.assertEqual(mail.outbox[-1].subject,'View By World purchase confirmed')
        item=o.items.get();self.assertEqual(item.license_kind,'commercial');self.assertEqual(item.fee_snapshot,Decimal('20.25'))
        license=item.license
        result=self.client.get(f'/api/licenses/{license.id}/download-url');self.assertEqual(result.data['expires_in'],300)
        response=self.client.get(result.data['url']);self.assertEqual(response.status_code,200);self.assertTrue(b''.join(response.streaming_content))
        self.assertEqual(self.client.get(f'/api/licenses/{license.id}/download?token=invalid').status_code,403)
        with patch('django.core.signing.time.time',return_value=time.time()+301):self.assertEqual(self.client.get(result.data['url']).status_code,403)
        self.assertEqual(self.client.post(f'/api/photos/{self.photo.id}/reviews',{'rating':5,'comment':'Excellent'},format='json').status_code,200);self.assertEqual(Review.objects.count(),1)
        result=self.client.get(f'/api/orders/{order}/invoice');self.assertEqual(result.status_code,200);self.assertTrue(b''.join(result.streaming_content).startswith(b'%PDF'))
        self.client.force_login(self.creator);balance=self.client.get('/api/payouts').data['balance'];self.assertEqual(balance['available'],'114.75')
        self.assertEqual(self.client.post('/api/payouts',{'amount':'115.00'},format='json').status_code,400)
        result=self.client.post('/api/payouts',{'amount':'100.00'},format='json');self.assertEqual(result.status_code,200,result.data)
        payout=Payout.objects.get();self.assertEqual(result.data['balance']['available'],'14.75')
        self.client.force_login(self.admin);self.assertEqual(self.client.post(f'/api/payouts/{payout.id}/review',{'decision':'paid'},format='json').status_code,200)
        metrics=self.client.get('/api/analytics?days=7').data;self.assertEqual(metrics['revenue'],'135.00');self.assertEqual(metrics['commission'],'20.25');self.assertEqual(metrics['paid'],1)

    @override_settings(RAZORPAY_KEY_ID='rzp_test_fake',RAZORPAY_KEY_SECRET='test-secret',ALLOW_SIMULATED_PAYMENTS=False)
    def test_razorpay_order_and_server_capture_verification(self):
        order=self.checkout()
        with patch('market.gateway.provider_request',return_value={'id':'order_test123'}) as provider:
            result=self.client.post(f'/api/payments/razorpay/{order}/order',{},format='json');self.assertEqual(result.status_code,200,result.data);self.assertEqual(result.data['amount'],10000);provider.assert_called_once()
        payload={'razorpay_payment_id':'pay_test123','razorpay_signature':'bad'}
        self.assertEqual(self.client.post(f'/api/payments/razorpay/{order}/verify',payload,format='json').status_code,400)
        payload['razorpay_signature']=hmac.new(b'test-secret',b'order_test123|pay_test123',hashlib.sha256).hexdigest()
        payment={'id':'pay_test123','order_id':'order_test123','currency':'INR','amount':10000,'status':'authorized'}
        with patch('market.gateway.provider_request',return_value=payment):self.assertEqual(self.client.post(f'/api/payments/razorpay/{order}/verify',payload,format='json').status_code,400)
        payment['status']='captured';payment['amount']=1
        with patch('market.gateway.provider_request',return_value=payment):self.assertEqual(self.client.post(f'/api/payments/razorpay/{order}/verify',payload,format='json').status_code,400)
        payment['amount']=10000
        with patch('market.gateway.provider_request',return_value=payment):
            self.assertEqual(self.client.post(f'/api/payments/razorpay/{order}/verify',payload,format='json').data['status'],'paid')
            self.assertEqual(self.client.post(f'/api/payments/razorpay/{order}/verify',payload,format='json').data['status'],'paid')
        self.assertEqual(License.objects.count(),1);self.assertEqual(Payment.objects.count(),1)

    @override_settings(RAZORPAY_KEY_ID='rzp_test_fake',RAZORPAY_KEY_SECRET='test-secret',RAZORPAY_WEBHOOK_SECRET='webhook-secret',ALLOW_SIMULATED_PAYMENTS=False)
    def test_signed_razorpay_webhook_idempotency(self):
        import json
        order=self.checkout()
        with patch('market.gateway.provider_request',return_value={'id':'order_webhook123'}):
            self.assertEqual(self.client.post(f'/api/payments/razorpay/{order}/order',{},format='json').status_code,200)
        details={'id':'pay_webhook123','order_id':'order_webhook123','currency':'INR','amount':10000,'status':'captured'}
        body=json.dumps({'event':'payment.captured','payload':{'payment':{'entity':details}}}).encode()
        client=APIClient();self.assertEqual(client.post('/api/payments/razorpay/webhook',body,content_type='application/json',HTTP_X_RAZORPAY_SIGNATURE='bad').status_code,403)
        signature=hmac.new(b'webhook-secret',body,hashlib.sha256).hexdigest()
        for _ in range(2):self.assertEqual(client.post('/api/payments/razorpay/webhook',body,content_type='application/json',HTTP_X_RAZORPAY_SIGNATURE=signature).status_code,200)
        self.assertEqual(Order.objects.get(pk=order).status,'paid');self.assertEqual(License.objects.count(),1);self.assertEqual(Payment.objects.count(),1)

    @override_settings(REQUIRE_VERIFIED_EMAIL=True)
    def test_email_verification_gate(self):
        p=self.buyer.profile;p.email_verified=False;p.save(update_fields=['email_verified'])
        self.client.force_login(self.buyer)
        self.client.post('/api/cart/items',{'photo_id':self.photo.id},format='json')
        self.assertEqual(self.client.post('/api/orders',{},format='json').status_code,403)
        p.email_verified=True;p.save(update_fields=['email_verified'])
        self.assertEqual(self.client.post('/api/orders',{},format='json').status_code,201)

    def test_email_verification_reset_and_totp(self):
        c=APIClient()
        data={'email':'new@example.test','name':'New','password':'TestPassword!2026','confirm_password':'TestPassword!2026','role':'customer'}
        self.assertEqual(c.post('/api/auth/register',data,format='json').status_code,200)
        otp=re.search(r'\b(\d{6})\b',mail.outbox[-1].body).group(1)
        self.assertEqual(c.post('/api/auth/register/verify',{'email_otp':otp},format='json').status_code,201)
        self.assertTrue(Profile.objects.get(user__email=data['email']).email_verified)
        self.assertEqual(c.post('/api/auth/reset/request',{'email':data['email']},format='json').status_code,200)
        uid,token=mail.outbox[-1].body.split('/#reset/',1)[1].strip().split('/')
        new='NewPassword!2026';self.assertEqual(c.post('/api/auth/reset/confirm',{'uid':uid,'token':token,'password':new},format='json').status_code,200)
        self.assertEqual(c.post('/api/auth/login',{'email':data['email'],'password':new},format='json').status_code,200)
        setup=c.post('/api/auth/2fa/setup',{'password':new},format='json');self.assertEqual(setup.status_code,200,setup.data)
        secret=base64.b32decode(setup.data['secret']);step=int(time.time())//30
        def code(s):
            digest=hmac.new(secret,struct.pack('>Q',s),hashlib.sha1).digest();off=digest[-1]&15;return f'{(struct.unpack(">I",digest[off:off+4])[0]&0x7fffffff)%1000000:06d}'
        self.assertEqual(c.post('/api/auth/2fa/enable',{'code':code(step)},format='json').status_code,200)
        c.logout();login=c.post('/api/auth/login',{'email':data['email'],'password':new},format='json');self.assertEqual(login.status_code,200);self.assertTrue(login.data['totp_required'])
        self.assertEqual(c.post('/api/auth/login',{'email':data['email'],'password':new,'code':code(step+1)},format='json').status_code,200)

    @skipUnless(available(),'CLIP model weights are optional in a fresh source checkout')
    def test_actual_clip_cross_modal_retrieval_uses_synthetic_images(self):
        import numpy as np
        with Image.open(io.BytesIO(jpeg_fixture('forest'))) as a,Image.open(io.BytesIO(jpeg_fixture('coast'))) as b:
            images=[image_embedding(a),image_embedding(b)]
        query=text_embeddings(['a green forest with leafy trees'])[0]
        self.assertTrue(all(vector.shape==(512,) for vector in images))
        self.assertTrue(all(np.isfinite(vector).all() for vector in images))
        self.assertTrue(all(abs(float(np.linalg.norm(vector))-1)<1e-5 for vector in images))
        self.assertGreater(float(np.dot(query,images[0])),float(np.dot(query,images[1])))
