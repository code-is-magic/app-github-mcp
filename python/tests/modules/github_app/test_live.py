"""The HTTP adapter against GitHub: ``make test-live``, with an App's credentials set.

``make test`` deselects them (the ``live`` marker). Without the credentials they skip, saying which
variables to set. They mint one read-only token and use it for nothing.
"""

import pytest
from pydantic import SecretStr

from app_github_mcp.modules.common.adapters.clock import SystemClock
from app_github_mcp.modules.github_app.adapters.http import GithubAppHttp
from app_github_mcp.modules.github_app.ports.outbound import App
from app_github_mcp.modules.github_app.settings import GithubAppSettings
from tests.live import require_env

pytestmark = [pytest.mark.live, pytest.mark.anyio]
OWNER, APP_ID, PRIVATE_KEY = "LIVE_APP_OWNER", "LIVE_APP_ID", "LIVE_APP_PRIVATE_KEY"


async def test_github_mints_a_token_with_what_was_asked_for() -> None:
    env = require_env(OWNER, APP_ID, PRIVATE_KEY)
    app = App(slug="live", app_id=env[APP_ID], private_key=SecretStr(env[PRIVATE_KEY]))
    port = GithubAppHttp(GithubAppSettings(), SystemClock())
    minted = await port.mint(app, env[OWNER], {"contents": "read", "metadata": "read"})
    assert minted.degraded == {}
