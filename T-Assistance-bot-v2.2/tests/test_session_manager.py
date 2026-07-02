import unittest
from unittest.mock import Mock, patch

from kiteconnect.exceptions import InputException, TokenException

from core import session_manager


class SessionManagerTests(unittest.TestCase):
    def test_valid_saved_token_reuses_existing_session(self):
        kite = Mock()
        kite.profile.return_value = {"user_name": "Test User"}

        with patch.object(session_manager, "get_kite", return_value=kite):
            profile = session_manager.connect()

        self.assertEqual(profile["user_name"], "Test User")
        kite.profile.assert_called_once_with()

    def test_expired_token_starts_authentication(self):
        kite = Mock()
        kite.profile.side_effect = TokenException("expired")
        authenticated = {"user_name": "Test User"}

        with (
            patch.object(session_manager, "get_kite", return_value=kite),
            patch.object(
                session_manager,
                "_authenticate",
                return_value=authenticated,
            ) as authenticate,
        ):
            profile = session_manager.connect()

        self.assertEqual(profile, authenticated)
        authenticate.assert_called_once_with(kite)

    def test_missing_token_response_starts_authentication(self):
        kite = Mock()
        kite.profile.side_effect = InputException(
            "Invalid `api_key` or `access_token`"
        )

        with (
            patch.object(session_manager, "get_kite", return_value=kite),
            patch.object(
                session_manager,
                "_authenticate",
                return_value={"user_name": "Test User"},
            ) as authenticate,
        ):
            profile = session_manager.connect()

        self.assertEqual(profile["user_name"], "Test User")
        authenticate.assert_called_once_with(kite)

    def test_request_token_is_exchanged_and_saved(self):
        kite = Mock()
        kite.login_url.return_value = "https://example.test/login"
        kite.generate_session.return_value = {"access_token": "new-token"}
        kite.profile.return_value = {"user_name": "Test User"}

        with (
            patch.object(session_manager, "API_SECRET", "valid-secret"),
            patch.object(
                session_manager,
                "_receive_request_token",
                return_value="request-token",
            ),
            patch.object(session_manager, "save_access_token") as save_token,
            patch.object(session_manager, "set_access_token") as set_token,
            patch("builtins.print"),
        ):
            profile = session_manager._authenticate(kite)

        kite.generate_session.assert_called_once_with(
            "request-token",
            api_secret="valid-secret",
        )
        save_token.assert_called_once_with("new-token")
        set_token.assert_called_once_with("new-token")
        self.assertEqual(profile["user_name"], "Test User")


if __name__ == "__main__":
    unittest.main()
