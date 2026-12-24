import base64, hashlib, hmac, io, secrets, struct, time
from urllib.parse import quote
from django.conf import settings
from django.contrib.auth import authenticate
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.hashers import make_password
from django.contrib.auth.tokens import default_token_generator
from django.core import signing
from django.core.mail import send_mail
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_encode, urlsafe_base64_decode
from django.views.decorators.csrf import csrf_protect
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.exceptions import ValidationError
from .models import Profile
from .throttles import OtpThrottle, EmailChangeThrottle, PasswordResetThrottle

def send_verification(user):
    token=signing.dumps({'id':user.pk,'email':user.email},salt='vbw.verify')
    url=f'{settings.PUBLIC_APP_URL}/#verify/{quote(token,safe="")}'
    send_mail('Verify your View By World email',f'Confirm your email: {url}',settings.DEFAULT_FROM_EMAIL,[user.email],fail_silently=True)

LOGIN_OTP_TTL=300
LOGIN_OTP_RESEND_WAIT=45
LOGIN_OTP_MAX_ATTEMPTS=5

def _login_otp_digest(challenge,code):
    return hmac.new(settings.SECRET_KEY.encode(),f'{challenge}:{code}'.encode(),hashlib.sha256).hexdigest()

def _email_hint(email):
    local,separator,domain=email.partition('@')
    return (local[:1]+'***'+separator+domain) if separator else 'your email address'

REGISTRATION_OTP_SESSION_KEY='registration_email_otp'
EMAIL_CHANGE_OTP_SESSION_KEY='email_change_otp'

def _registration_challenge(email,resend_after=LOGIN_OTP_RESEND_WAIT):
    return {'otp_required':True,'email_hint':_email_hint(email),'totp_required':False,'expires_in':LOGIN_OTP_TTL,'resend_after':resend_after,'registration_required':True}

def issue_registration_otp(request,email,name,account_type,password=None,resend=False):
    now=int(time.time());pending=request.session.get(REGISTRATION_OTP_SESSION_KEY)
    if resend:
        if not pending or pending.get('email')!=email:raise ValidationError({'detail':'Start account creation again to request a code.'})
        remaining=LOGIN_OTP_RESEND_WAIT-(now-pending.get('sent_at',0))
        if remaining>0:raise ValidationError({'detail':f'Please wait {remaining} seconds before requesting another code.'})
        challenge=pending['challenge']
    else:
        challenge=pending.get('challenge') if pending and pending.get('email')==email and pending.get('expires_at',0)>now else secrets.token_urlsafe(24)
        if pending and pending.get('email')==email and pending.get('expires_at',0)>now and now-pending.get('sent_at',0)<LOGIN_OTP_RESEND_WAIT:
            pending.update({'name':name,'account_type':account_type,'password_hash':make_password(password)})
            request.session[REGISTRATION_OTP_SESSION_KEY]=pending
            return _registration_challenge(email,LOGIN_OTP_RESEND_WAIT-(now-pending.get('sent_at',0)))
    code=f'{secrets.randbelow(1_000_000):06d}'
    try:sent=send_mail('Verify your View By World account',f'Your email verification code is {code}. It expires in 5 minutes. If you did not request it, you can ignore this email.',settings.DEFAULT_FROM_EMAIL,[email],fail_silently=False)
    except Exception as exc:raise ValidationError({'detail':'We could not send the verification code. Please try again shortly.'}) from exc
    if not sent:raise ValidationError({'detail':'We could not send the verification code. Please try again shortly.'})
    password_hash=pending.get('password_hash') if resend and pending else make_password(password)
    request.session[REGISTRATION_OTP_SESSION_KEY]={'email':email,'name':name,'account_type':account_type,'password_hash':password_hash,'challenge':challenge,'digest':_login_otp_digest(challenge,code),'expires_at':now+LOGIN_OTP_TTL,'sent_at':now,'attempts':0}
    request.session.set_expiry(LOGIN_OTP_TTL*2)
    return _registration_challenge(email)

def verify_registration_otp(request,code):
    pending=request.session.get(REGISTRATION_OTP_SESSION_KEY)
    if not pending:raise ValidationError({'email_otp':'Verification code expired. Start account creation again.'})
    if int(time.time())>pending.get('expires_at',0):
        request.session.pop(REGISTRATION_OTP_SESSION_KEY,None)
        raise ValidationError({'email_otp':'Verification code expired. Start account creation again.'})
    if pending.get('attempts',0)>=LOGIN_OTP_MAX_ATTEMPTS:
        request.session.pop(REGISTRATION_OTP_SESSION_KEY,None)
        raise ValidationError({'email_otp':'Too many incorrect codes. Start account creation again.'})
    valid=isinstance(code,str) and len(code)==6 and code.isdigit() and hmac.compare_digest(pending.get('digest',''),_login_otp_digest(pending['challenge'],code))
    if not valid:
        pending['attempts']=pending.get('attempts',0)+1
        if pending['attempts']>=LOGIN_OTP_MAX_ATTEMPTS:request.session.pop(REGISTRATION_OTP_SESSION_KEY,None)
        else:request.session[REGISTRATION_OTP_SESSION_KEY]=pending
        raise ValidationError({'email_otp':'Enter the six-digit code sent to your email.'})
    request.session.pop(REGISTRATION_OTP_SESSION_KEY,None)
    return pending

def issue_email_change_otp(request,user,email,resend=False):
    email=email.lower().strip();now=int(time.time());pending=request.session.get(EMAIL_CHANGE_OTP_SESSION_KEY)
    if resend:
        if not pending or pending.get('user_id')!=user.pk or pending.get('email')!=email:raise ValidationError({'detail':'Request an email change code first.'})
        remaining=LOGIN_OTP_RESEND_WAIT-(now-pending.get('sent_at',0))
        if remaining>0:raise ValidationError({'detail':f'Please wait {remaining} seconds before requesting another code.'})
        challenge=pending['challenge']
    else:
        challenge=secrets.token_urlsafe(24)
    code=f'{secrets.randbelow(1_000_000):06d}'
    try:sent=send_mail('Verify your new View By World email',f'Your email change code is {code}. It expires in 5 minutes. If you did not request this change, you can ignore this email.',settings.DEFAULT_FROM_EMAIL,[email],fail_silently=False)
    except Exception as exc:raise ValidationError({'detail':'We could not send the verification code. Please try again shortly.'}) from exc
    if not sent:raise ValidationError({'detail':'We could not send the verification code. Please try again shortly.'})
    request.session[EMAIL_CHANGE_OTP_SESSION_KEY]={'user_id':user.pk,'email':email,'challenge':challenge,'digest':_login_otp_digest(challenge,code),'expires_at':now+LOGIN_OTP_TTL,'sent_at':now,'attempts':0}
    return {'otp_required':True,'email_hint':_email_hint(email),'expires_in':LOGIN_OTP_TTL,'resend_after':LOGIN_OTP_RESEND_WAIT}

def verify_email_change_otp(request,user,code):
    pending=request.session.get(EMAIL_CHANGE_OTP_SESSION_KEY)
    if not pending or pending.get('user_id')!=user.pk:raise ValidationError({'email_otp':'Verification code expired. Request a new code.'})
    if int(time.time())>pending.get('expires_at',0) or pending.get('attempts',0)>=LOGIN_OTP_MAX_ATTEMPTS:
        request.session.pop(EMAIL_CHANGE_OTP_SESSION_KEY,None)
        raise ValidationError({'email_otp':'Verification code expired or too many attempts. Request a new code.'})
    valid=isinstance(code,str) and len(code)==6 and code.isdigit() and hmac.compare_digest(pending.get('digest',''),_login_otp_digest(pending['challenge'],code))
    if not valid:
        pending['attempts']=pending.get('attempts',0)+1
        if pending['attempts']>=LOGIN_OTP_MAX_ATTEMPTS:request.session.pop(EMAIL_CHANGE_OTP_SESSION_KEY,None)
        else:request.session[EMAIL_CHANGE_OTP_SESSION_KEY]=pending
        raise ValidationError({'email_otp':'Enter the six-digit code sent to your new email.'})
    request.session.pop(EMAIL_CHANGE_OTP_SESSION_KEY,None)
    return pending['email']

@api_view(['POST'])
@permission_classes([AllowAny])
@csrf_protect
@throttle_classes([OtpThrottle])
def resend_registration_otp(request):
    pending=request.session.get(REGISTRATION_OTP_SESSION_KEY)
    if not pending:raise ValidationError({'detail':'Start account creation before requesting a code.'})
    return Response(issue_registration_otp(request,pending['email'],pending['name'],pending['account_type'],resend=True))

@api_view(['POST'])
@throttle_classes([OtpThrottle])
def resend_verification(request):
    p=get_object_or_404(Profile,user=request.user)
    if not p.email_verified:send_verification(request.user)
    return Response({'detail':'Verification email requested.'})

@api_view(['POST'])
@permission_classes([AllowAny])
@csrf_protect
def verify_email(request):
    try:data=signing.loads(request.data.get('token',''),salt='vbw.verify',max_age=86400)
    except (signing.BadSignature,TypeError):raise ValidationError({'detail':'Verification link expired or invalid.'})
    profile=get_object_or_404(Profile,user_id=data['id'],user__email=data['email'])
    profile.email_verified=True;profile.save(update_fields=['email_verified'])
    return Response({'detail':'Email verified.'})

@api_view(['POST'])
@csrf_protect
@throttle_classes([EmailChangeThrottle])
def request_email_change(request):
    from django.core.validators import validate_email
    email=str(request.data.get('email','')).lower().strip()
    try:validate_email(email)
    except DjangoValidationError:raise ValidationError({'email':'Enter a valid email.'})
    if email==request.user.email.lower():raise ValidationError({'email':'This is already your current email.'})
    if User.objects.filter(email__iexact=email).exclude(pk=request.user.pk).exists() or User.objects.filter(username__iexact=email).exclude(pk=request.user.pk).exists():raise ValidationError({'email':'An account with this email already exists.'})
    return Response(issue_email_change_otp(request,request.user,email))

@api_view(['POST'])
@csrf_protect
@throttle_classes([OtpThrottle])
def resend_email_change(request):
    pending=request.session.get(EMAIL_CHANGE_OTP_SESSION_KEY)
    if not pending or pending.get('user_id')!=request.user.pk:raise ValidationError({'detail':'Request an email change code first.'})
    return Response(issue_email_change_otp(request,request.user,pending['email'],resend=True))

@api_view(['POST'])
@csrf_protect
@throttle_classes([OtpThrottle])
def verify_email_change(request):
    email=verify_email_change_otp(request,request.user,str(request.data.get('email_otp','')).strip())
    if User.objects.filter(email__iexact=email).exclude(pk=request.user.pk).exists() or User.objects.filter(username__iexact=email).exclude(pk=request.user.pk).exists():raise ValidationError({'email':'An account with this email already exists.'})
    request.user.email=email;request.user.username=email;request.user.save(update_fields=['email','username'])
    profile=get_object_or_404(Profile,user=request.user);profile.email_verified=True;profile.save(update_fields=['email_verified'])
    return Response({'detail':'Email updated and verified.','user':{'email':email,'email_verified':True}})

@api_view(['POST'])
@permission_classes([AllowAny])
@csrf_protect
@throttle_classes([PasswordResetThrottle])
def request_reset(request):
    email=str(request.data.get('email','')).lower().strip()
    user=User.objects.filter(username=email,is_active=True).first()
    if user:
        uid=urlsafe_base64_encode(force_bytes(user.pk));token=default_token_generator.make_token(user)
        url=f'{settings.PUBLIC_APP_URL}/#reset/{uid}/{token}'
        send_mail('Reset your View By World password',f'Use this password reset link: {url}',settings.DEFAULT_FROM_EMAIL,[user.email],fail_silently=True)
    return Response({'detail':'If an account exists, a password reset email has been requested.'})

@api_view(['POST'])
@permission_classes([AllowAny])
@csrf_protect
@throttle_classes([PasswordResetThrottle])
def reset_password(request):
    try:uid=force_str(urlsafe_base64_decode(str(request.data.get('uid',''))));user=User.objects.get(pk=uid,is_active=True)
    except (User.DoesNotExist,ValueError,TypeError,UnicodeError):raise ValidationError({'detail':'Invalid reset link.'})
    if not default_token_generator.check_token(user,str(request.data.get('token',''))):raise ValidationError({'detail':'Invalid or expired reset link.'})
    password=request.data.get('password','')
    if not isinstance(password,str):raise ValidationError({'password':'Invalid password.'})
    try:validate_password(password,user)
    except DjangoValidationError as exc:raise ValidationError({'password':exc.messages})
    user.set_password(password);user.save(update_fields=['password'])
    return Response({'detail':'Password changed. Sign in with your new password.'})

def totp_step(secret,code,last_step=-1):
    if not isinstance(code,str) or len(code)!=6 or not code.isdigit():return None
    key=base64.b32decode(secret,casefold=True)
    current=int(time.time())//30
    for step in (current-1,current,current+1):
        digest=hmac.new(key,struct.pack('>Q',step),hashlib.sha1).digest()
        offset=digest[-1]&15
        expected=f'{(struct.unpack(">I",digest[offset:offset+4])[0]&0x7fffffff)%1000000:06d}'
        if step>last_step and hmac.compare_digest(expected,code):return step
    return None

def check_login_totp(user,code):
    with transaction.atomic():
        profile=Profile.objects.select_for_update().filter(user=user).first()
        if not profile or not profile.totp_secret:return
        step=totp_step(profile.totp_secret,code,profile.totp_last_step)
        if step is None:raise ValidationError({'code':'Enter a valid unused authenticator code.'})
        profile.totp_last_step=step;profile.save(update_fields=['totp_last_step'])

@api_view(['POST'])
def setup_totp(request):
    import qrcode
    p=get_object_or_404(Profile,user=request.user)
    if p.totp_secret:raise ValidationError({'detail':'Two-factor authentication is already enabled.'})
    if not request.user.check_password(str(request.data.get('password',''))):raise ValidationError({'password':'Confirm your current password.'})
    secret=base64.b32encode(secrets.token_bytes(20)).decode()
    request.session['totp_pending']=secret
    uri=f'otpauth://totp/View%20By%20World:{quote(request.user.email)}?secret={secret}&issuer=View%20By%20World'
    data=io.BytesIO();qrcode.make(uri).save(data,format='PNG')
    return Response({'secret':secret,'qr':'data:image/png;base64,'+base64.b64encode(data.getvalue()).decode()})

@api_view(['POST'])
def enable_totp(request):
    secret=request.session.get('totp_pending')
    if not secret:raise ValidationError({'detail':'Start authenticator setup first.'})
    step=totp_step(secret,str(request.data.get('code','')))
    if step is None:raise ValidationError({'code':'Invalid authenticator code.'})
    with transaction.atomic():
        p=Profile.objects.select_for_update().get(user=request.user)
        if p.totp_secret:raise ValidationError({'detail':'Already enabled.'})
        p.totp_secret=secret;p.totp_last_step=step;p.save(update_fields=['totp_secret','totp_last_step'])
    request.session.pop('totp_pending',None)
    return Response({'detail':'Two-factor authentication enabled.'})

@api_view(['POST'])
def disable_totp(request):
    if not request.user.check_password(str(request.data.get('password',''))):raise ValidationError({'password':'Incorrect password.'})
    with transaction.atomic():
        p=Profile.objects.select_for_update().get(user=request.user)
        if p.totp_secret and totp_step(p.totp_secret,str(request.data.get('code','')),p.totp_last_step) is None:raise ValidationError({'code':'Invalid or already used code.'})
        p.totp_secret='';p.totp_last_step=-1;p.save(update_fields=['totp_secret','totp_last_step'])
    return Response({'detail':'Two-factor authentication disabled.'})
