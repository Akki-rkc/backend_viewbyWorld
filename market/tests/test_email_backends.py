import json
from unittest.mock import Mock, patch

from django.core.mail import EmailMessage
from django.test import SimpleTestCase, override_settings

from market.email_backends import RESEND_ENDPOINT, ResendEmailBackend


@override_settings(RESEND_API_KEY="re_test_key", RESEND_TIMEOUT=7)
class ResendEmailBackendTests(SimpleTestCase):
    def setUp(self):
        self.message = EmailMessage(
            "Account verification",
            "Your verification code is 123456.",
            "View By World <noreply@example.test>",
            ["customer@example.test"],
        )

    @patch("market.email_backends.urlopen")
    def test_sends_json_to_resend_over_https(self, urlopen):
        response = Mock()
        response.status = 200
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        urlopen.return_value = response

        sent = ResendEmailBackend().send_messages([self.message])

        self.assertEqual(sent, 1)
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, RESEND_ENDPOINT)
        self.assertEqual(request.get_header("Authorization"), "Bearer re_test_key")
        self.assertEqual(urlopen.call_args.kwargs["timeout"], 7)
        self.assertEqual(
            json.loads(request.data),
            {
                "from": "View By World <noreply@example.test>",
                "to": ["customer@example.test"],
                "subject": "Account verification",
                "text": "Your verification code is 123456.",
            },
        )

    @patch("market.email_backends.urlopen", side_effect=TimeoutError("timeout"))
    def test_timeout_raises_without_exposing_provider_data(self, _urlopen):
        with self.assertRaisesRegex(RuntimeError, "email provider over HTTPS"):
            ResendEmailBackend().send_messages([self.message])

    @patch("market.email_backends.urlopen", side_effect=TimeoutError("timeout"))
    def test_fail_silently_returns_zero(self, _urlopen):
        sent = ResendEmailBackend(fail_silently=True).send_messages([self.message])

        self.assertEqual(sent, 0)
