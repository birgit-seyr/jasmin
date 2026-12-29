#!/bin/sh
# =============================================================================
# refresh_bunny_edges.sh — inside the gateway container: fetch Bunny's edge
# lists and rewrite /etc/nginx/bunny_edges/edges.conf, the addresses whose
# X-Forwarded-For the origin gate trusts (render_config.sh). The gateway's
# 12-hourly loop runs it before its reload, so an edge Bunny adds is trusted
# within a day; scripts/refresh_bunny_edge_ips.sh does the same from the host
# at a deploy.
#
# What keeps the list trustworthy:
#   * An entry may hold only the characters of one address, so an error page or
#     a tampered answer can't add a directive or a network range, and it has to
#     be a public address: IPv4 outside the private, loopback, link-local and
#     multicast ranges, IPv6 in 2000::/3.
#   * An answer with too few addresses leaves the file as it is.
#   * nginx checks the config with the new file in place; if it refuses, the
#     previous file comes back.
# Any failure leaves the list as it was, which is safe: an edge missing from it
# is not trusted, and its requests keep the edge's address.
# =============================================================================
set -eu

# Without the origin gate nothing reads the list.
[ -n "${BUNNY_ORIGIN_SECRET:-}" ] || exit 0

DIR=/etc/nginx/bunny_edges
TARGET=$DIR/edges.conf
NEW=$DIR/.edges.conf.gateway-new
PREVIOUS=$DIR/.edges.conf.gateway-previous
# A path instead of an address reads the answer from a file, for CI's check of
# this script (scripts/check_gateway_config.sh).
V4_SOURCE=${BUNNY_EDGES_V4_SOURCE:-https://api.bunny.net/system/edgeserverlist}
V6_SOURCE=${BUNNY_EDGES_V6_SOURCE:-https://api.bunny.net/system/edgeserverlist/ipv6}
# Bunny lists several hundred of each; far fewer means a broken answer.
MIN_V4=100
MIN_V6=20
# Four numbers up to 255 without leading zeros: nginx would read 010.0.0.1 as
# 10.0.0.1, and look a number above 255 up as a host name.
V4_OCTET='(25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9]?[0-9])'
V4_PUBLIC="^$V4_OCTET(\\.$V4_OCTET){3}\$"
V4_NEVER_A_PROXY='^(0|10|127|22[4-9]|2[3-5][0-9])\.|^169\.254\.|^192\.168\.|^172\.(1[6-9]|2[0-9]|3[01])\.'
# 2000::/3, the global unicast addresses.
V6_PUBLIC='^[23][0-9a-f]{3}:[0-9a-f:]{2,34}$'

fail() { echo "refresh_bunny_edges.sh: $* — the edge list stays as it is" >&2; exit 1; }

# $1 = source, $2 = the pattern every entry has to match. Prints one address
# per line. The answer is a JSON list of strings; anything else leaves
# characters no address has, and the pattern refuses it.
addresses() {
    case "$1" in
        /*) answer=$(cat "$1") || fail "can't read $1" ;;
        *)  answer=$(wget -q -T 30 --header 'Accept: application/json' -O - "$1") || fail "no answer from $1" ;;
    esac
    entries=$(printf '%s' "$answer" | tr -d ' \t\r\n"' | sed 's/^\[//; s/\]$//' | tr ',' '\n' | tr 'A-F' 'a-f')
    if printf '%s\n' "$entries" | grep -qvE "$2"; then
        fail "$1 holds an entry that is not one public address"
    fi
    printf '%s\n' "$entries"
}

v4=$(addresses "$V4_SOURCE" "$V4_PUBLIC") || exit 1
v6=$(addresses "$V6_SOURCE" "$V6_PUBLIC") || exit 1
if printf '%s\n' "$v4" | grep -qE "$V4_NEVER_A_PROXY"; then
    fail "$V4_SOURCE holds a private, loopback, link-local or multicast address"
fi
n4=$(printf '%s\n' "$v4" | wc -l | tr -d ' ')
n6=$(printf '%s\n' "$v6" | wc -l | tr -d ' ')
if [ "$n4" -lt "$MIN_V4" ] || [ "$n6" -lt "$MIN_V6" ]; then
    fail "only $n4 IPv4 and $n6 IPv6 edges returned (at least $MIN_V4 and $MIN_V6 expected)"
fi

{
    echo "# Written by nginx/refresh_bunny_edges.sh in the gateway — do not edit by hand."
    echo "# $n4 IPv4 + $n6 IPv6 Bunny edge servers, fetched $(date -u +%Y-%m-%dT%H:%M:%SZ)."
    printf '%s\n%s\n' "$v4" "$v6" | sed 's/.*/set_real_ip_from &;/'
} > "$NEW"

# Compare the addresses, not the timestamp line.
if [ "$(grep '^set_real_ip_from' "$TARGET" 2>/dev/null || true)" = "$(grep '^set_real_ip_from' "$NEW")" ]; then
    rm -f "$NEW"
    echo "refresh_bunny_edges.sh: $TARGET already lists these $n4 IPv4 + $n6 IPv6 edges"
    exit 0
fi

# Moved over the target, so nginx never reads a half-written file; the names
# beside it don't match the gateway's *.conf include. nginx then checks the
# whole config with the new list, and the previous one comes back if it refuses.
rm -f "$PREVIOUS"
[ ! -f "$TARGET" ] || cp "$TARGET" "$PREVIOUS"
mv "$NEW" "$TARGET"
if ! nginx -t >/dev/null 2>&1; then
    if [ -f "$PREVIOUS" ]; then mv "$PREVIOUS" "$TARGET"; else rm -f "$TARGET"; fi
    fail "nginx refuses the config with the new list"
fi
rm -f "$PREVIOUS"
echo "refresh_bunny_edges.sh: $TARGET now lists $n4 IPv4 + $n6 IPv6 edges"
