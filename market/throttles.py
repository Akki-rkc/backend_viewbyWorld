from rest_framework.throttling import SimpleRateThrottle


class IpRateThrottle(SimpleRateThrottle):
    """Rate limit auth endpoints per client IP using Django's configured cache."""
    scope = 'auth_login'

    def get_cache_key(self, request, view):
        return self.cache_format % {'scope': self.scope, 'ident': self.get_ident(request)}


class LoginThrottle(IpRateThrottle):
    scope = 'auth_login'


class RegistrationThrottle(IpRateThrottle):
    scope = 'auth_register'


class OtpThrottle(IpRateThrottle):
    scope = 'auth_otp'


class PasswordResetThrottle(IpRateThrottle):
    scope = 'auth_password_reset'


class EmailChangeThrottle(IpRateThrottle):
    scope = 'auth_email_change'
