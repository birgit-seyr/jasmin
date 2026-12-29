"""The gateway's limits on what one client may hold or send, in
nginx/nginx.conf.template: a worker per CPU, short timeouts for a request's
header and body, and a body limit of 1 MB that only the API locations raise.

CI's gateway job (scripts/check_gateway_config.sh) posts an oversized body to
the served config; this reads the template, so it runs without Docker.
"""

from __future__ import annotations

import pytest

from apps.shared.tests.test_gateway_origin_gate import (
    _blocks,
    _config,
    _https_server,
    _normalized,
)

HTTPS_HOSTS = ["*.${FRONTEND_DOMAIN}", "${SUPER_ADMIN_SUBDOMAIN}.${FRONTEND_DOMAIN}"]


def _own_directives(body: str) -> str:
    """``body`` without its nested blocks, whitespace collapsed."""
    depth = 0
    kept: list[str] = []
    for character in body:
        if character == "{":
            depth += 1
        elif character == "}":
            depth -= 1
        elif depth == 0:
            kept.append(character)
    return _normalized("".join(kept))


class TestConnectionLimits:
    def test_a_worker_per_cpu(self):
        assert "worker_processes auto;" in _own_directives(_config())

    def test_a_slow_header_or_body_is_dropped_early(self):
        (http,) = _blocks(_config(), r"\bhttp")
        directives = _own_directives(http)
        assert "client_header_timeout 10s;" in directives
        assert "client_body_timeout 15s;" in directives


class TestBodyLimits:
    def test_the_default_is_one_megabyte(self):
        (http,) = _blocks(_config(), r"\bhttp")
        assert "client_max_body_size 1m;" in _own_directives(http)

    @pytest.mark.parametrize("server_name", HTTPS_HOSTS)
    def test_only_the_api_takes_uploads(self, server_name):
        server = _https_server(_config(), server_name)
        (api,) = _blocks(server, r"\blocation /api/")
        assert "client_max_body_size 50M;" in _normalized(api)
        raised = [
            body
            for body in _blocks(server, r"\blocation[^{;]*")
            if "client_max_body_size" in body
            and "client_max_body_size 64k;" not in _normalized(body)
        ]
        assert raised == [api]
