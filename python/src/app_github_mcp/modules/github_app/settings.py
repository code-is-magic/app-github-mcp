"""Where GitHub's API is, read from the environment.

The Apps' credentials are not here: a feature passes the App to use with each call.
"""

from pydantic_settings import BaseSettings, SettingsConfigDict

from app_github_mcp.outbound.http import BaseUrl


class GithubAppSettings(BaseSettings):
    """This integration's configuration: the only place it is read from the environment."""

    model_config = SettingsConfigDict(
        env_prefix="APP_GITHUB_MCP_GITHUB_APP_",
        frozen=True,
        extra="ignore",
        hide_input_in_errors=True,
    )

    base_url: BaseUrl = "https://api.github.com"
