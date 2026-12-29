"""The contract suite against every implementation of the port.

The fake, and the HTTP adapter over httpx2's MockTransport playing GitHub (D50).
"""

import httpx2
import pytest

from app_github_mcp.modules.github_app.adapters.http import GithubAppHttp
from app_github_mcp.modules.github_app.ports.outbound import GithubAppPort
from app_github_mcp.modules.github_app.settings import GithubAppSettings
from tests.conftest import FixedClock
from tests.modules.github_app.contract import APP, HELD, OWNER, GithubAppContract
from tests.modules.github_app.fakes import FakeGithubApp, GithubApi


class TestFakeGithubApp(GithubAppContract):
    implementation = FakeGithubApp

    @pytest.fixture
    def port(self) -> GithubAppPort:
        return FakeGithubApp({(APP.slug, OWNER.lower()): HELD})


class TestGithubAppHttp(GithubAppContract):
    implementation = GithubAppHttp

    @pytest.fixture
    def port(self) -> GithubAppPort:
        api = GithubApi({APP.app_id: {OWNER.lower(): 9001}}, held={APP.app_id: dict(HELD)})
        return GithubAppHttp(
            GithubAppSettings(), FixedClock(), transport=httpx2.MockTransport(api.handler)
        )
