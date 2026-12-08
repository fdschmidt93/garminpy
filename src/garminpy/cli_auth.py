"""`garminpy auth` commands."""

from __future__ import annotations

import click

from garminpy.cli_common import get_authed_client, token_dir_of


def register(root: click.Group) -> None:
    @root.group()
    def auth() -> None:
        """Manage Garmin Connect authentication (tokens: root --token-dir)."""

    @auth.command()
    @click.option("--email", prompt=True)
    @click.option("--password", prompt=True, hide_input=True)
    @click.pass_context
    def login(ctx: click.Context, email: str, password: str) -> None:
        """Authenticate with Garmin Connect and save tokens."""
        from garminconnect import Garmin

        token_dir = token_dir_of(ctx)
        client = Garmin(email=email, password=password, prompt_mfa=lambda: click.prompt("MFA code"))
        try:
            client.login()
        except Exception as e:
            raise click.ClickException(f"Login failed: {e}") from e
        token_dir.mkdir(parents=True, exist_ok=True)
        client.garth.dump(str(token_dir))
        click.echo(f"Authenticated as {client.full_name}. Tokens saved to {token_dir}")

    @auth.command()
    @click.pass_context
    def status(ctx: click.Context) -> None:
        """Check that saved tokens are valid."""
        client = get_authed_client(ctx)
        click.echo(f"Authenticated as {client.full_name}")
