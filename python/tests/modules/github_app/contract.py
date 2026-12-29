"""What every implementation of the port must do, whatever is behind it: the fake, each adapter.

``test_contract.py`` runs it against each of them, so a feature tested with the fake can trust the
real adapter to behave the same. Add a test here for each promise the port makes.
"""

import pytest

from app_github_mcp.modules.github_app.ports.outbound import (
    GithubAppNotFoundError,
    GithubAppPort,
    GithubAppRejectedError,
    Permissions,
)
from tests.conftest import NOW
from tests.modules.github_app.fakes import an_app
from tests.outbound import ContractSuite

OWNER = "Example-User"
APP = an_app()
HELD: Permissions = {"contents": "write", "issues": "read", "metadata": "read"}


class GithubAppContract(ContractSuite):
    """The suite; in each ``port``, ``APP`` holds exactly ``HELD`` on ``OWNER``."""

    async def test_a_token_for_what_is_held(self, port: GithubAppPort) -> None:
        minted = await port.mint(APP, OWNER, {"contents": "read"})
        assert minted.token.get_secret_value().startswith("ghs_")
        assert minted.expires_at > NOW
        assert minted.degraded == {}

    async def test_the_owners_case_does_not_matter(self, port: GithubAppPort) -> None:
        assert (await port.mint(APP, OWNER.upper(), None)).degraded == {}

    async def test_what_is_not_held_is_left_out_and_named(self, port: GithubAppPort) -> None:
        minted = await port.mint(APP, OWNER, {"contents": "write", "issues": "write"})
        assert minted.degraded == {"issues": "wanted write, granted read"}

    async def test_holding_nothing_that_was_asked_for_is_refused(self, port: GithubAppPort) -> None:
        with pytest.raises(GithubAppRejectedError):
            await port.mint(APP, OWNER, {"actions": "read", "metadata": "read"})

    async def test_an_account_without_the_app_is_not_found(self, port: GithubAppPort) -> None:
        with pytest.raises(GithubAppNotFoundError):
            await port.mint(APP, "nobody", None)

    async def test_no_token_shows_when_it_is_printed(self, port: GithubAppPort) -> None:
        assert "ghs_" not in repr(await port.mint(APP, OWNER, None))
