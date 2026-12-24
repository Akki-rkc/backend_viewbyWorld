"""Optional Google OAuth and Cloud Vision web-match provider."""
import base64
import hashlib
import io
import json
import secrets
from datetime import timedelta
from urllib.parse import urlencode,urlparse
from urllib.request import Request,urlopen
from urllib.error import URLError
from django.conf import settings
from django.contrib.auth import login
from django.contrib.auth.models import User
from django.db import transaction,IntegrityError
from django.db.models import Q
from django.http import JsonResponse,HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.decorators import api_view,permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.exceptions import PermissionDenied,ValidationError,APIException
from rest_framework.response import Response
from PIL import Image
from .models import Profile,ExternalIdentity,Photo,WebMonitor,CopyrightMatch


def request_json(url,body=None,headers=None):
    req=Request(url,data=body,headers=headers or {})
    try:
        with urlopen(req,timeout=30) as response:return json.load(response)
    except (URLError,TimeoutError,ValueError):raise APIException('External provider is temporarily unavailable.')


@api_view(['GET'])
@permission_classes([AllowAny])
def integrations(request):
    return Response({'google':bool(settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET),'web_detection':bool(settings.GOOGLE_VISION_API_KEY)})


def google_start(request):
    if not settings.GOOGLE_CLIENT_ID or not settings.GOOGLE_CLIENT_SECRET:return JsonResponse({'detail':'Google OAuth is not configured.'},status=503)
    state=secrets.token_urlsafe(32);verifier=secrets.token_urlsafe(64)
    challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
    request.session['google_oauth']={'state':state,'verifier':verifier,'user':request.user.pk if request.user.is_authenticated else None}
    params={'client_id':settings.GOOGLE_CLIENT_ID,'redirect_uri':settings.GOOGLE_REDIRECT_URI,'response_type':'code','scope':'openid email profile','state':state,'code_challenge':challenge,'code_challenge_method':'S256','prompt':'select_account'}
    return HttpResponseRedirect('https://accounts.google.com/o/oauth2/v2/auth?'+urlencode(params))


def google_callback(request):
    flow=request.session.pop('google_oauth',None)
    if not flow or not secrets.compare_digest(str(request.GET.get('state','')),flow['state']) or not request.GET.get('code'):
        return JsonResponse({'detail':'Invalid or expired OAuth flow.'},status=400)
    try:
        token=request_json('https://oauth2.googleapis.com/token',urlencode({'code':request.GET['code'],'client_id':settings.GOOGLE_CLIENT_ID,'client_secret':settings.GOOGLE_CLIENT_SECRET,'redirect_uri':settings.GOOGLE_REDIRECT_URI,'grant_type':'authorization_code','code_verifier':flow['verifier']}).encode(),{'Content-Type':'application/x-www-form-urlencoded'})
        claims=request_json('https://openidconnect.googleapis.com/v1/userinfo',headers={'Authorization':'Bearer '+token['access_token']})
        email=str(claims.get('email','')).lower();subject=str(claims.get('sub',''))
        if not email or not subject or claims.get('email_verified') is not True:raise ValueError('Unverified account')
        with transaction.atomic():
            identity=ExternalIdentity.objects.select_related('user').filter(subject=subject).first()
            if flow['user']:
                if not request.user.is_authenticated or request.user.pk!=flow['user'] or request.user.email.lower()!=email or (identity and identity.user_id!=request.user.pk):raise ValueError('Account mismatch')
                if ExternalIdentity.objects.filter(user=request.user).exclude(subject=subject).exists():raise ValueError('Existing identity')
                ExternalIdentity.objects.get_or_create(user=request.user,defaults={'subject':subject});user=request.user
            elif identity:user=identity.user
            else:
                if User.objects.filter(Q(email__iexact=email)|Q(username__iexact=email)).exists():raise ValueError('Sign in and link this Google account first')
                user=User.objects.create_user(username=email,email=email);Profile.objects.create(user=user,display_name=str(claims.get('name',email))[:100],email_verified=True);ExternalIdentity.objects.create(user=user,subject=subject)
            if not user.is_active or (not flow['user'] and (user.is_staff or getattr(user.profile,'totp_secret',''))):raise ValueError('Use the existing account authentication flow')
            login(request,user,backend='django.contrib.auth.backends.ModelBackend')
        return HttpResponseRedirect('/#explore')
    except (APIException,ValueError,KeyError,IntegrityError):return JsonResponse({'detail':'Google sign-in could not be completed. Existing accounts must link after password sign-in.'},status=400)


def scan_monitor(monitor):
    if not settings.GOOGLE_VISION_API_KEY:raise ValidationError('Cloud Vision API key is not configured.')
    if not monitor.enabled:return 0
    with monitor.photo.original.open('rb') as source:
        image=Image.open(source);image.thumbnail((1200,1200));buffer=io.BytesIO();image.convert('RGB').save(buffer,format='JPEG',quality=85)
    body={'requests':[{'image':{'content':base64.b64encode(buffer.getvalue()).decode()},'features':[{'type':'WEB_DETECTION','maxResults':20}]}]}
    result=request_json('https://vision.googleapis.com/v1/images:annotate',json.dumps(body).encode(),{'Content-Type':'application/json','X-Goog-Api-Key':settings.GOOGLE_VISION_API_KEY})
    response=result.get('responses',[{}])[0]
    if response.get('error'):raise APIException('Cloud Vision returned an error.')
    detection=response.get('webDetection',{});count=0
    for key,kind in [('fullMatchingImages','web_full'),('partialMatchingImages','web_partial'),('pagesWithMatchingImages','web_page')]:
        for match in detection.get(key,[]):
            url=str(match.get('url',''))[:500]
            if urlparse(url).scheme not in ('https','http') or not urlparse(url).netloc:continue
            _,created=CopyrightMatch.objects.get_or_create(owner=monitor.photo.owner,photo=monitor.photo,source_url=url,match_type=kind,defaults={'score':float(match.get('score',0) or 0)})
            count+=int(created)
    monitor.last_scan=timezone.now();monitor.last_error='';monitor.save(update_fields=['last_scan','last_error'])
    return count


@api_view(['GET','POST'])
def web_monitors(request):
    if getattr(getattr(request.user,'profile',None),'role','')!='photographer':raise PermissionDenied()
    if request.method=='POST':
        photo=get_object_or_404(Photo,owner=request.user,pk=request.data.get('photo'),status='approved')
        enabled=request.data.get('enabled') is True
        if enabled and not settings.GOOGLE_VISION_API_KEY:raise ValidationError('Configure a Cloud Vision API key first.')
        monitor,_=WebMonitor.objects.update_or_create(photo=photo,defaults={'enabled':enabled})
        if enabled and request.data.get('scan') is True:scan_monitor(monitor)
    return Response({'configured':bool(settings.GOOGLE_VISION_API_KEY),'monitors':[{'photo':m.photo_id,'title':m.photo.title,'enabled':m.enabled,'last_scan':m.last_scan,'error':m.last_error} for m in WebMonitor.objects.filter(photo__owner=request.user).select_related('photo')],'matches':[{'photo':m.photo.title,'source':m.source_url,'kind':m.match_type,'date':m.created_at} for m in CopyrightMatch.objects.filter(owner=request.user,match_type__startswith='web_').select_related('photo').order_by('-id')[:100]]})

