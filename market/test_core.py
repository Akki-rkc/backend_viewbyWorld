import io, tempfile
from uuid import uuid4
from decimal import Decimal
from PIL import Image
from django.contrib.auth.models import User
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings, TransactionTestCase
from django.db import close_old_connections
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from rest_framework.test import APITestCase, APIClient
from .models import Category, Profile, Photo, Order, License, Payment, DownloadLog

class MarketplaceTests(APITestCase):
    def setUp(self):
        self.media=tempfile.TemporaryDirectory(); self.addCleanup(self.media.cleanup)
        self.settings=override_settings(MEDIA_ROOT=self.media.name,EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend'); self.settings.enable(); self.addCleanup(self.settings.disable)
        self.creator=self.make_user('creator','photographer'); self.buyer=self.make_user('buyer','customer'); self.other=self.make_user('other','customer'); self.admin=self.make_user('admin','customer',True)
        self.category=Category.objects.create(name='Travel')

    def make_user(self,name,kind,staff=False):
        user=User.objects.create_user(username=name+'@example.test',email=name+'@example.test',password='TestPassword!2026',is_staff=staff)
        Profile.objects.create(user=user,role=kind,display_name=name); return user

    def image(self):
        buf=io.BytesIO(); Image.new('RGB',(320,200),'green').save(buf,format='JPEG'); return SimpleUploadedFile('sample.jpg',buf.getvalue(),content_type='image/jpeg')

    def upload(self):
        self.client.force_login(self.creator)
        result=self.client.post('/api/photos',{'title':'Forest','description':'Green photo','category':self.category.id,'price':'250.00','rights_confirmed':'true','image':self.image()},format='multipart')
        self.assertEqual(result.status_code,201,result.data); return result.data['id']

    def approve(self,photo):
        self.client.force_login(self.admin); result=self.client.post(f'/api/photos/{photo}/review',{'decision':'approved'},format='json');self.assertEqual(result.status_code,200)

    def checkout(self):
        photo=self.upload();self.approve(photo);self.client.force_login(self.buyer)
        self.assertEqual(self.client.post('/api/cart/items',{'photo_id':photo},format='json').status_code,200)
        result=self.client.post('/api/orders',{'total':'0.01'},format='json');self.assertEqual(result.status_code,201,result.data);self.assertEqual(result.data['total'],'250.00');return result.data['id'],photo

    def pay(self,order,ref,outcome='success'):
        return self.client.post('/api/payments/events',{'order_id':order,'event_ref':str(ref),'outcome':outcome},format='json')

    def test_registration_login_and_duplicate(self):
        c=APIClient(enforce_csrf_checks=True); c.get('/api/auth/session'); token=c.cookies['csrftoken'].value
        data={'email':'new@example.test','name':'New Customer','password':'Strong!Pass2026','confirm_password':'Strong!Pass2026','role':'customer'}
        weak={**data,'email':'weak@example.test','password':'short1'}
        self.assertEqual(c.post('/api/auth/register',weak,format='json',HTTP_X_CSRFTOKEN=token).status_code,400)
        self.assertEqual(c.post('/api/auth/register',data,format='json').status_code,403)
        result=c.post('/api/auth/register',data,format='json',HTTP_X_CSRFTOKEN=token);self.assertEqual(result.status_code,200,getattr(result,'data',None))
        import re
        otp=re.search(r'\b(\d{6})\b',mail.outbox[-1].body).group(1)
        result=c.post('/api/auth/register/verify',{'email_otp':otp},format='json',HTTP_X_CSRFTOKEN=token);self.assertEqual(result.status_code,201,getattr(result,'data',None))
        token=c.cookies['csrftoken'].value;c.post('/api/auth/logout',{},format='json',HTTP_X_CSRFTOKEN=token)
        self.assertEqual(c.post('/api/auth/register',data,format='json',HTTP_X_CSRFTOKEN=token).status_code,400)
        self.assertEqual(c.post('/api/auth/login',{'email':data['email'],'password':data['password']},format='json',HTTP_X_CSRFTOKEN=token).status_code,200)

    def test_invalid_image_and_pending_visibility(self):
        self.client.force_login(self.creator)
        result=self.client.post('/api/photos',{'title':'Bad','description':'Invalid','category':self.category.id,'price':'200.00','rights_confirmed':'true','image':SimpleUploadedFile('bad.jpg',b'not image')},format='multipart');self.assertEqual(result.status_code,400);self.assertEqual(Photo.objects.count(),0)
        photo=self.upload();self.client.logout();self.assertEqual(self.client.get('/api/photos').data['count'],0);self.assertEqual(self.client.get(f'/api/photos/{photo}/preview').status_code,404)
        self.approve(photo);self.client.logout();self.assertEqual(self.client.get('/api/photos?q=Forest').data['count'],1);response=self.client.get(f'/api/photos/{photo}/preview');self.assertEqual(response.status_code,200);self.assertTrue(b''.join(response.streaming_content))

    def test_ownership_and_privacy(self):
        photo=self.upload();self.approve(photo);self.client.force_login(self.other)
        self.assertEqual(self.client.patch(f'/api/photos/{photo}',{'status':'withdrawn'},format='json').status_code,403)
        self.assertEqual(self.client.post(f'/api/photos/{photo}/review',{'decision':'rejected'},format='json').status_code,403)
        path=Photo.objects.get(pk=photo).original.name;self.assertEqual(self.client.get('/media/'+path).status_code,404)

    def test_payment_failure_success_idempotency_and_download(self):
        order,photo=self.checkout(); failed=self.pay(order,uuid4(),'failed');self.assertEqual(failed.data['status'],'pending');self.assertEqual(License.objects.count(),0)
        ref=uuid4();success=self.pay(order,ref);self.assertEqual(success.data['status'],'paid');self.assertEqual(License.objects.count(),1)
        self.assertEqual(self.pay(order,ref).data['status'],'paid');self.assertEqual(self.pay(order,uuid4()).data['status'],'paid');self.assertEqual(License.objects.count(),1);self.assertEqual(Payment.objects.count(),2)
        license_id=License.objects.get().id;result=self.client.get(f'/api/licenses/{license_id}/download');self.assertEqual(result.status_code,200);self.assertTrue(b''.join(result.streaming_content));self.assertEqual(DownloadLog.objects.count(),1)
        self.client.force_login(self.other);self.assertEqual(self.client.get(f'/api/licenses/{license_id}/download').status_code,404);self.assertEqual(self.client.get(f'/api/orders/{order}').status_code,404)
        self.client.force_login(self.creator);studio=self.client.get('/api/photographer');self.assertEqual(studio.data['revenue'],'250.00')

    def test_price_snapshot_and_report(self):
        order,photo=self.checkout(); p=Photo.objects.get(pk=photo);p.price=Decimal('500.00');p.save()
        self.assertEqual(self.pay(order,uuid4()).data['total'],'250.00')
        self.assertEqual(self.client.post(f'/api/photos/{photo}/report',{'reason':'Concern'},format='json').status_code,201)
        self.client.force_login(self.admin); result=self.client.get('/api/admin-dashboard');self.assertEqual(len(result.data['reports']),1)
        report_id=result.data['reports'][0]['id'];self.assertEqual(self.client.post(f'/api/reports/{report_id}/resolve',{'resolution':'Reviewed'},format='json').status_code,204)

    def test_failed_finalization_rolls_back(self):
        order,photo=self.checkout()
        with patch('market.views.License.objects.get_or_create',side_effect=RuntimeError('simulated interruption')):
            self.assertEqual(self.pay(order,uuid4()).status_code,500)
        self.assertEqual(Order.objects.get(pk=order).status,'pending')
        self.assertEqual(Payment.objects.count(),0);self.assertEqual(License.objects.count(),0)
        self.assertEqual(self.pay(order,uuid4()).data['status'],'paid')

class PaymentConcurrencyTests(TransactionTestCase):
    def test_concurrent_confirmations_create_one_license(self):
        from .models import OrderItem
        buyer=User.objects.create_user(username='concurrent@example.test',password='TestPassword!2026')
        category=Category.objects.create(name='Concurrency')
        photo=Photo.objects.create(owner=buyer,category=category,title='Test',description='Test',price=Decimal('100'),original='unused.jpg',preview='unused.jpg',width=1,height=1,rights_confirmed=True,status='approved')
        order=Order.objects.create(customer=buyer,total=Decimal('100'))
        OrderItem.objects.create(order=order,photo=photo,title_snapshot=photo.title,price_snapshot=photo.price,license_snapshot=photo.license_terms)
        clients=[APIClient(),APIClient()]
        for client in clients: client.force_login(buyer)
        def confirm(client):
            close_old_connections()
            try: return client.post('/api/payments/events',{'order_id':order.id,'event_ref':str(uuid4()),'outcome':'success'},format='json').status_code
            finally: close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool: self.assertEqual(list(pool.map(confirm,clients)),[200,200])
        self.assertEqual(License.objects.count(),1);self.assertEqual(Payment.objects.count(),1);self.assertEqual(Order.objects.get(pk=order.id).status,'paid')
