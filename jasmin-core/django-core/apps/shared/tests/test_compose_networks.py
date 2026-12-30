"""Which containers of docker-compose.yml Uptime Kuma shares a network with.

A container on two networks can be reached on both, so a service that listens
and joins Kuma's network is open to it past the gateway's allowlist and rate
limits. The gateway itself may join, to publish Kuma's status page: its ports
are public anyway, and the expected set then gains it.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3].parent.parent
COMPOSE = REPO_ROOT / "docker-compose.yml"


def _neighbours(service: str) -> set[str]:
    """The other services on any network of ``service``."""
    if not COMPOSE.is_file():
        pytest.skip("docker-compose.yml is not in this checkout")
    services = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]
    networks = {
        name: set(definition.get("networks", ["default"]))
        for name, definition in services.items()
    }
    return {
        name
        for name, joined in networks.items()
        if name != service and joined & networks[service]
    }


def test_uptime_kuma_reaches_only_glitchtip_and_what_pushes_to_it():
    # huey and backup listen on nothing.
    assert _neighbours("uptime-kuma") == {"backup", "glitchtip-web", "huey"}
