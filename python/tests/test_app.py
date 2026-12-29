"""Composition root: settings, CORS, observability, and every registered module served.

Seeded by template-core: yours.
"""

import importlib
import json
import logging
import pkgutil
import subprocess
import sys
from traceback import format_exception

import pytest
import structlog
import uvicorn
from dirty_equals import IsDatetime
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from pydantic_settings import BaseSettings

import app_github_mcp as package
from app_github_mcp import __version__, main, observability
from app_github_mcp.main import REQUEST_LOGGERS, SERVICE, create_app
from app_github_mcp.module import Module
from app_github_mcp.registry import build_modules
from app_github_mcp.settings import Settings

ORIGIN = "http://localhost:5173"
LINE = '%s - "%s %s HTTP/%s" %d'  # uvicorn's


def a_module(name: str) -> Module:
    """A module serving nothing, for the composition root's own checks."""
    return Module(
        name=name,
        description="d",
        router=APIRouter(),
    )


@pytest.fixture
def configured(monkeypatch: pytest.MonkeyPatch) -> None:
    """The settings without a default, made up."""
    account = {"owner": "example-user"}
    account |= dict.fromkeys(("readonly_app", "write_app", "admin_app"), "example-app")
    monkeypatch.setenv("APP_GITHUB_MCP_GATEWAY_UPSTREAM", "http://mcp.test")
    monkeypatch.setenv("APP_GITHUB_MCP_GATEWAY_ACCOUNTS", json.dumps([account]))


def test_settings_read_the_prefixed_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_GITHUB_MCP_CORS_ORIGINS", f'["{ORIGIN}"]')
    monkeypatch.setenv("CORS_ORIGINS", '["https://unprefixed.example"]')
    assert Settings().cors_origins == (ORIGIN,)


def test_a_wrong_setting_is_named_without_its_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_GITHUB_MCP_LOG_LEVEL", "made-up-value")
    with pytest.raises(ValidationError, match="log_level\n  Input should be 'DEBUG'") as caught:
        Settings()
    assert "made-up-value" not in "".join(format_exception(caught.value))


def test_no_settings_class_shows_a_value_in_its_errors() -> None:
    """Every one in the app, a module's own too, sets ``hide_input_in_errors=True``."""
    for module in pkgutil.walk_packages(package.__path__, f"{package.__name__}."):
        if ".migrations." not in module.name:  # those run when Alembic imports them
            importlib.import_module(module.name)
    classes: list[type[BaseSettings]] = [BaseSettings]
    for known in classes:
        classes.extend(known.__subclasses__())
    ours = [cls for cls in classes if cls.__module__.split(".")[0] == package.__name__]
    assert Settings in ours
    without = [cls for cls in ours if not cls.model_config.get("hide_input_in_errors")]
    assert not without, f"add hide_input_in_errors=True to the model_config of {without}"


@pytest.mark.usefixtures("configured")
def test_the_server_finds_the_app_by_name() -> None:
    """The image runs ``uvicorn app_github_mcp.main:app``."""
    app = main.app
    assert isinstance(app, FastAPI)
    assert (app.title, app.version) == (SERVICE, __version__)


def test_the_app_does_not_start_without_its_settings() -> None:
    with pytest.raises(ValidationError, match="upstream"):
        _ = main.app


def test_no_request_line_is_logged(capfd: pytest.CaptureFixture[str]) -> None:
    """Started as the image starts it: uvicorn sets up its loggers, then the app starts."""
    loggers = [logging.getLogger(name) for name in REQUEST_LOGGERS]
    access = loggers[0]
    app = create_app(modules=())
    uvicorn.Config(app)  # sets them up
    try:
        access.info(LINE, "made-up", "GET", "/before", "1.1", 200)
        with TestClient(app):
            access.info(LINE, "made-up", "GET", "/private?made=up", "1.1", 200)
            assert all(logger.disabled for logger in loggers)
    finally:
        for logger in loggers:
            logger.disabled = False
    out = "".join(capfd.readouterr())
    assert "/before" in out
    assert "/private" not in out


def test_nothing_else_is_made_up_by_name() -> None:
    assert not hasattr(main, "application")


def test_healthz(client: TestClient) -> None:
    r = client.get("/healthz")
    assert (r.status_code, r.json()) == (200, {"status": "ok"})


def test_no_cors_headers_by_default(client: TestClient) -> None:
    r = client.get("/healthz", headers={"Origin": ORIGIN})
    assert "access-control-allow-origin" not in r.headers


def test_cors_enabled_only_for_configured_origins() -> None:
    client = TestClient(create_app(Settings(cors_origins=(ORIGIN,)), modules=()))
    assert (
        client.get("/healthz", headers={"Origin": ORIGIN}).headers["access-control-allow-origin"]
        == ORIGIN
    )
    other = client.get("/healthz", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in other.headers


def test_create_app_reads_settings_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_GITHUB_MCP_CORS_ORIGINS", f'["{ORIGIN}"]')
    r = TestClient(create_app(modules=())).get("/healthz", headers={"Origin": ORIGIN})
    assert r.headers["access-control-allow-origin"] == ORIGIN


def test_observability_renders_json_lines(capsys: pytest.CaptureFixture[str]) -> None:
    observability.configure(service="test", level="DEBUG", json=True)
    structlog.get_logger().info("checked", answer=42)
    line = json.loads(capsys.readouterr().out)
    assert line == {
        "event": "checked",
        "answer": 42,
        "level": "info",
        "timestamp": IsDatetime(iso_string=True),
    }


def test_observability_filters_below_the_level(capsys: pytest.CaptureFixture[str]) -> None:
    observability.configure(service="test", level="WARNING", json=False)
    structlog.get_logger().info("hidden")
    structlog.get_logger().warning("shown")
    out = capsys.readouterr().out
    assert "shown" in out
    assert "hidden" not in out


@pytest.mark.parametrize("as_json", [True, False])
def test_a_logged_error_has_its_traceback_but_no_local_variables(
    capsys: pytest.CaptureFixture[str], *, as_json: bool
) -> None:
    def fails_holding_a_value() -> None:
        held = "made-up-value".upper()  # upper: a traceback quotes this line
        raise ValueError(len(held))

    observability.configure(service="test", json=as_json)
    try:
        fails_holding_a_value()
    except ValueError:
        structlog.get_logger().exception("failed")
    out = capsys.readouterr().out
    assert "fails_holding_a_value" in out
    assert "ValueError" in out
    assert "MADE-UP-VALUE" not in out


# A new process without rich, where structlog would pick better-exceptions (a stand-in here).
WITHOUT_RICH = """
import sys, types
better = types.ModuleType("better_exceptions")
better.format_exception = lambda kind, error, trace: [repr(trace.tb_frame.f_locals)]
sys.modules.update(rich=None, better_exceptions=better)
import structlog
from app_github_mcp import observability

def fails():
    held = "made-up-value".upper()
    try:
        raise ValueError(len(held))
    except ValueError:
        structlog.get_logger().exception("failed")

fails()
observability.configure(service="test", json=False)
fails()
"""


def test_without_rich_a_logged_error_has_no_local_variables() -> None:
    script = [sys.executable, "-c", WITHOUT_RICH]
    # ruff: ignore[subprocess-without-shell-equals-true] this interpreter, on the script above
    out = subprocess.run(script, capture_output=True, text=True, check=True).stdout
    assert out.count("ValueError: 13") == 2
    assert "MADE-UP-VALUE" not in out


# A new process that configures structlog itself, then imports the app's modules.
CONFIGURED_FIRST = """
import structlog
renderer = structlog.dev.ConsoleRenderer()
chosen, formatter = iter([renderer]), renderer.exception_formatter
structlog.configure(processors=chosen)
import app_github_mcp.module
assert structlog.get_config()["processors"] is chosen
assert list(chosen) == [renderer]
assert renderer.exception_formatter is formatter
"""


def test_the_projects_own_logging_configuration_is_left_alone() -> None:
    script = [sys.executable, "-c", CONFIGURED_FIRST]
    # ruff: ignore[subprocess-without-shell-equals-true] this interpreter, on the script above
    subprocess.run(script, check=True)


@pytest.mark.usefixtures("configured")
def test_the_registered_modules_are_served_from_the_root() -> None:
    assert [module.name for module in build_modules()] == ["gateway"]
    with TestClient(create_app(Settings())) as client:
        assert client.get("/healthz").json() == {"status": "ok"}
        assert client.get("/readyz").json()["status"] == "down"
        assert client.get("/anything/else").status_code == 401


def test_every_module_is_wired_in() -> None:
    """The composition root serves whatever modules it is given (none, or one with no tools)."""
    served = create_app(Settings(), modules=(a_module("notes"),))
    with TestClient(served) as client:
        assert client.get("/healthz").status_code == 200


def test_module_names_must_be_unique() -> None:
    module = a_module("notes")
    with pytest.raises(ValueError, match="unique"):
        create_app(Settings(), modules=(module, module))


@pytest.mark.parametrize("name", ["", "Notes", "two words", "kebab-case", "_private", "x__y"])
def test_module_names_must_be_snake_case(name: str) -> None:
    with pytest.raises(ValueError, match="snake_case"):
        a_module(name)


def test_unknown_route_is_a_json_404(client: TestClient) -> None:
    r = client.get("/api/nope")
    assert (r.status_code, r.json()) == (404, {"detail": "Not Found"})
