"""Thin wrapper around garminconnect.Garmin for session management."""

from pathlib import Path

from garminconnect import Garmin


DEFAULT_TOKEN_DIR = Path.home() / ".garminconnect"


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
    return client
