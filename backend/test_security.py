import os
import unittest
from types import SimpleNamespace

from starlette.responses import Response

from security import set_session_cookies, valid_csrf_token


class SessionCookieTests(unittest.TestCase):
    def setUp(self):
        os.environ["AUTH_SECRET_KEY"] = "test-secret-key-with-at-least-32-bytes"
        os.environ["AUTH_COOKIE_SECURE"] = "0"
        os.environ["AUTH_COOKIE_SAMESITE"] = "lax"

    def test_csrf_token_requires_matching_signed_cookie_and_header(self):
        response = Response()
        set_session_cookies(response, SimpleNamespace(id=7))
        token = response.headers["x-csrf-token"]

        self.assertTrue(valid_csrf_token(token, token))
        self.assertFalse(valid_csrf_token(token, token + "tampered"))
        self.assertFalse(valid_csrf_token("forged.token", "forged.token"))

    def test_session_cookie_is_http_only_and_csrf_cookie_is_readable(self):
        response = Response()
        set_session_cookies(response, SimpleNamespace(id=7))
        cookies = response.headers.getlist("set-cookie")

        session_cookie = next(cookie for cookie in cookies if cookie.startswith("emae_session="))
        csrf_cookie = next(cookie for cookie in cookies if cookie.startswith("emae_csrf="))
        self.assertIn("httponly", session_cookie.lower())
        self.assertNotIn("httponly", csrf_cookie.lower())


if __name__ == "__main__":
    unittest.main()
