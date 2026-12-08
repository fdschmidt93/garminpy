"""Thin wrapper around garminconnect.Garmin for session management."""

from __future__ import annotations

import threading
from pathlib import Path

from garminconnect import Garmin


DEFAULT_TOKEN_DIR = Path.home() / ".garminconnect"


def _configure_garth_for_app_retries(client: Garmin) -> None:
    """Disable urllib3's unjittered retries and guard garth's mutable default headers."""
    client.garth.configure(retries=0)
    orig_request = client.garth.request

    def _safe_request(method, subdomain, path, /, **kwargs):
        headers = kwargs.get("headers")
        kwargs["headers"] = {} if headers is None else dict(headers)
        return orig_request(method, subdomain, path, **kwargs)

    client.garth.request = _safe_request


def get_client(token_dir: Path = DEFAULT_TOKEN_DIR) -> Garmin:
    """Return an authenticated Garmin client using saved tokens.

    Raises RuntimeError if no tokens are found. Use `garminpy auth login` first.
    """
    token_dir = Path(token_dir)
    if not token_dir.exists():
        raise RuntimeError(
            f"No tokens found at {token_dir}. Run `garminpy auth login` first."
        )
    client = Garmin()
    client.login(str(token_dir))
    _configure_garth_for_app_retries(client)
    return client


def clone_client(client, refresh_lock: threading.Lock | None = None):
    """Return a thread-isolated copy of an authenticated Garmin client.

    Each worker thread gets its own ``garth.Client`` (own ``requests.Session``
    and ``last_resp``) while sharing the already-loaded OAuth tokens and profile
    metadata—avoiding extra login calls and preventing ``garth``'s shared state
    from racing across threads. Non-``Garmin`` clients (e.g. test fakes) are
    returned as-is.
    """
    if not isinstance(client, Garmin):
        return client
    copy = Garmin(is_cn=client.is_cn)
    copy.display_name = client.display_name
    copy.full_name = client.full_name
    copy.unit_system = client.unit_system
    copy.garth.domain = client.garth.domain
    copy.garth.oauth1_token = client.garth.oauth1_token
    copy.garth.oauth2_token = client.garth.oauth2_token
    _configure_garth_for_app_retries(copy)

    if refresh_lock is not None:
        orig_refresh = copy.garth.refresh_oauth2

        def _safe_refresh():
            with refresh_lock:
                parent_tok = client.garth.oauth2_token
                if parent_tok is not None and not parent_tok.expired:
                    copy.garth.oauth2_token = parent_tok
                    return
                orig_refresh()
                client.garth.oauth2_token = copy.garth.oauth2_token

        copy.garth.refresh_oauth2 = _safe_refresh

    return copy
