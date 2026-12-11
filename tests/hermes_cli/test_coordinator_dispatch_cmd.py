"""CLI contracts for the coordinator dispatch bridge."""

import argparse
import hashlib
import json
import os
import stat
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from hermes_cli.coordinator_dispatch_cmd import cmd_coordinator_dispatch
from hermes_cli.subcommands.coordinator_dispatch import build_coordinator_dispatch_parser


_FACTORY_ROUTES = (
    "bigflow.factory.main.v1",
    "bigflow.factory.p1.v1",
    "bigflow.factory.p2.v1",
)
_FACTORY_HANDSHAKE = "__hermes_factory_handshake_v1__"


def test_parser_accepts_route_and_repeated_argument_tokens():
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command")
    build_coordinator_dispatch_parser(subparsers)

    args = parser.parse_args(
        ["coordinator-dispatch", "--route", "bigflow", "--arg", "one", "--arg", "two"]
    )

    assert args.command == "coordinator-dispatch"
    assert args.route == "bigflow"
    assert args.arg == ["one", "two"]
    assert args.func is cmd_coordinator_dispatch


@pytest.mark.parametrize(
    ("payload", "expected_rc"),
    [
        ({"outcome": "executed", "returncode": 0}, 0),
        ({"outcome": "ready", "success": True}, 0),
        ({"outcome": "busy", "returncode": 75}, 75),
        ({"outcome": "failed", "returncode": 23}, 23),
        ({"outcome": "error"}, 1),
    ],
)
def test_command_prints_tool_json_and_maps_exit_code(monkeypatch, capsys, payload, expected_rc):
    payload_text = json.dumps(payload)
    monkeypatch.setattr(
        "tools.coordinator_dispatch.coordinator_dispatch",
        lambda route, args: payload_text,
    )

    rc = cmd_coordinator_dispatch(SimpleNamespace(route="bigflow", arg=["one"]))

    assert rc == expected_rc
    assert capsys.readouterr().out == payload_text + "\n"


def test_command_returns_nonzero_when_tool_output_is_not_json(monkeypatch, capsys):
    monkeypatch.setattr(
        "tools.coordinator_dispatch.coordinator_dispatch",
        lambda route, args: "not-json",
    )

    rc = cmd_coordinator_dispatch(SimpleNamespace(route="bigflow", arg=None))

    assert rc == 1
    assert capsys.readouterr().out == "not-json\n"


@pytest.mark.platforms("linux")
def test_cli_handshake_ready_exits_zero_without_provider_or_network(tmp_path):
    from hermes_constants import enable_coordinator_dispatch_profile

    home = tmp_path / "hermes" / "profiles" / "orchestrator"
    launcher = tmp_path / "synthetic-bigflow-launcher"
    launcher.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    launcher.chmod(launcher.stat().st_mode | stat.S_IXUSR)
    routes = {
        route: {
            "argv": [str(launcher)],
            "allowed_args": [],
            "timeout_seconds": 10,
            "sha256": hashlib.sha256(launcher.read_bytes()).hexdigest(),
        }
        for route in _FACTORY_ROUTES
    }
    home.mkdir(parents=True)
    (home / "config.yaml").write_text(
        json.dumps(
            {
                "platform_toolsets": {"cli": ["coordinator_dispatch"]},
                "coordinator_dispatch": {"routes": routes},
            }
        ),
        encoding="utf-8",
    )
    assert enable_coordinator_dispatch_profile(home) is True

    environment = os.environ.copy()
    environment.pop("PYTHONPATH", None)
    environment.update(
        HOME=str(home.parent),
        HERMES_HOME=str(home),
        HERMES_DISABLE_LAZY_INSTALLS="1",
    )
    process = subprocess.run(
        [
            sys.executable,
            "-m",
            "hermes_cli.main",
            "coordinator-dispatch",
            "--route",
            _FACTORY_HANDSHAKE,
        ],
        cwd=Path(__file__).resolve().parents[2],
        env=environment,
        check=False,
        capture_output=True,
        text=True,
        timeout=15,
    )

    assert process.returncode == 0, process.stderr
    assert json.loads(process.stdout) == {
        "outcome": "ready",
        "executed": False,
        "success": True,
        "protocol_version": 1,
        "marker_version": 1,
        "routes": list(_FACTORY_ROUTES),
    }
