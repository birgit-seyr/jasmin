#!/bin/sh
# =============================================================================
# check_gateway_config.sh — CI's check of the production gateway config. It
# runs INSIDE the gateway's nginx image, with the repo's nginx/ directory at
# /work; from the repo root:
#
#   docker network create gateway-check
#   docker run --rm --network gateway-check \
#     --network-alias backend --network-alias frontend \
#     -v "$PWD/nginx:/work:ro" \
#     -v "$PWD/scripts/check_gateway_config.sh:/check.sh:ro" \
#     <the gateway's image in docker-compose.yml> sh /check.sh
#   docker network rm gateway-check
#
# It renders the config through nginx/render_config.sh, as the gateway does,
# with the origin gate off and on, runs `nginx -t` on each, and serves both:
# which tenant requests get through, which client IP the backend sees, that
# the origin secret never reaches it, that only the API takes a large body,
# that security.txt is served and current, and that the access log masks the
# token of a mailed link and carries the backend's request id. Last it runs the
# gateway's refresh of the edge list (nginx/refresh_bunny_edges.sh) on answers
# read from files. A throwaway self-signed certificate satisfies the
# ssl_certificate paths. nginx asks Docker's DNS for the upstream names, which
# only a network created by hand has; the aliases point both at this container.
# =============================================================================
set -eu
apk add --no-cache openssl curl >/dev/null 2>&1
export FRONTEND_DOMAIN=ci.example.test SUPER_ADMIN_SUBDOMAIN=adminci
export BACKEND_HOST=backend BACKEND_PORT=8000 FRONTEND_HOST=frontend FRONTEND_PORT=80
mkdir -p /etc/letsencrypt/live/$FRONTEND_DOMAIN /etc/nginx/templates /etc/nginx/bunny_edges
openssl req -x509 -newkey rsa:2048 -nodes -days 1 \
  -keyout /etc/letsencrypt/live/$FRONTEND_DOMAIN/privkey.pem \
  -out /etc/letsencrypt/live/$FRONTEND_DOMAIN/fullchain.pem \
  -subj "/CN=$FRONTEND_DOMAIN" >/dev/null 2>&1
# The files the gateway mounts next to the template.
mkdir -p /etc/nginx/super_admin_allowlist
cp /work/super_admin_allowlist/super_admin_allowed_ips.conf /etc/nginx/super_admin_allowlist/super_admin_allowed_ips.conf
cp /work/security_headers.conf /etc/nginx/security_headers.conf
cp /work/security_headers_admin.conf /etc/nginx/security_headers_admin.conf
cp /work/nginx.conf.template /etc/nginx/templates/nginx.conf.template
# The image links the access log to stdout; a file can be read back.
access_log=/var/log/nginx/access.log
rm -f $access_log
check_config() {
  out=$(nginx -t 2>&1) || { echo "$out"; exit 1; }
  echo "$out"
  # `nginx -t` exits 0 on a "conflicting server name" — but that
  # warning means the super-admin host is shadowed by the wildcard
  # block and its allowlist never applies. Treat it as a failure.
  if echo "$out" | grep -qiE 'conflicting server name'; then
    echo "FAIL: nginx reported a conflicting server name — super-admin host would route to the wrong (unrestricted) block"
    exit 1
  fi
}
code() {
  host=$1 path=$2; shift 2
  curl -sk -o /dev/null -w '%{http_code}' --resolve "$host:443:127.0.0.1" "https://$host$path" "$@" || true
}
expect() {
  if [ "$1" = closed ] && [ "$2" != 000 ]; then echo "FAIL: $3 answered $2, expected a closed connection"; exit 1; fi
  if [ "$1" = served ] && [ "$2" = 000 ]; then echo "FAIL: $3 was refused"; exit 1; fi
  echo "ok: $3 -> $2"
}
tenant=farm.$FRONTEND_DOMAIN
# What the backend receives: a one-shot listener on the backend port records
# the proxied request and answers it after a second, with a request id. nc gets
# a stdin that stays open: in the background its stdin would be /dev/null, and
# nc half-closes on that EOF as soon as nginx connects — sometimes before nginx
# has sent the request, which then fails.
upstream_headers() {
  rm -f /tmp/upstream_request
  {
    sleep 1
    printf 'HTTP/1.1 200 OK\r\nX-Request-ID: 0123456789ab\r\nContent-Length: 0\r\nConnection: close\r\n\r\n'
    sleep 4
  } | nc -l -p 8000 > /tmp/upstream_request &
  listener=$!
  for _ in $(seq 50); do
    netstat -ltn 2>/dev/null | grep -q ':8000 ' && break
    sleep 0.1
  done
  code $tenant /api/ -H 'X-Forwarded-For: 198.51.100.7' --max-time 2 "$@" >/dev/null
  kill $listener 2>/dev/null || true
  tr -d '\r' < /tmp/upstream_request
}
# The origin gate off, as on a server without BUNNY_ORIGIN_SECRET.
sh /work/render_config.sh
check_config
# Off, the edge's address stays the client: a forwarded one isn't trusted.
echo "set_real_ip_from 127.0.0.1;" > /etc/nginx/bunny_edges/edges.conf
nginx
sleep 1  # nginx's first lookup of the upstream names
upstream_headers -H 'X-Origin-Secret: anything' > /tmp/off
grep -qx 'X-Real-IP: 127.0.0.1' /tmp/off || { echo "FAIL: with the gate off the client IP came from X-Forwarded-For"; cat /tmp/off; exit 1; }
grep -qE '^X-Forwarded-For: .*, 127\.0\.0\.1$' /tmp/off || { echo "FAIL: with the gate off X-Forwarded-For doesn't end with the peer"; cat /tmp/off; exit 1; }
echo "ok: gate off keeps the peer's address"
# A body over the default limit is refused everywhere but under /api/ (no
# backend runs here, so the API answers 502 once nginx has taken the body).
head -c 2097152 /dev/zero > /tmp/two_megabytes
outside=$(code $tenant / -X POST --data-binary @/tmp/two_megabytes)
[ "$outside" = 413 ] || { echo "FAIL: a 2 MB body to / answered $outside, expected 413"; exit 1; }
inside=$(code $tenant /api/ -X POST --data-binary @/tmp/two_megabytes --max-time 10)
[ "$inside" != 413 ] || { echo "FAIL: a 2 MB body to /api/ was refused"; exit 1; }
echo "ok: bodies over 1 MB pass only under /api/"
# security.txt on the apex and the tenant hosts, valid now and for under a year.
now=$(date -u +%Y%m%d%H%M%S)
for host in $FRONTEND_DOMAIN $tenant; do
  security_txt=$(curl -sk --resolve "$host:443:127.0.0.1" "https://$host/.well-known/security.txt" || true)
  expires=$(echo "$security_txt" | sed -n 's/^Expires: //p' | tr -dc 0-9)
  if ! echo "$security_txt" | grep -q '^Contact: https://' ||
    [ "${expires:-0}" -le "$now" ] || [ "${expires:-0}" -ge $((now + 10000000000)) ]; then
    echo "FAIL: security.txt on $host"; echo "$security_txt"; exit 1
  fi
done
echo "ok: security.txt is served and current"
# The access log masks the token of a mailed link, in the request line and in
# the referrer, and an address searched for in the email log.
code $tenant /set-password/s3cretT0ken >/dev/null
code $tenant /reset-password/MQ/s3cretT0ken >/dev/null
code $tenant /api/auth/invitations/s3cretT0ken/ -H "Referer: https://$tenant/waiting-list-offer/s3cretT0ken" >/dev/null
code $tenant /api/auth/invitations/accept/ >/dev/null
code $tenant "/api/?page=2&recipient=someone@example.test&status=sent" >/dev/null
nginx -s stop; sleep 0.5
logged() {
  grep -qF -- "$1" $access_log || { echo "FAIL: the access log lacks $1"; cat $access_log; exit 1; }
}
if grep -q -e s3cretT0ken -e someone@example.test $access_log; then
  echo "FAIL: the access log holds a mailed link's token or a searched address"; cat $access_log; exit 1
fi
logged '"GET /set-password/<token> HTTP/'
logged '"GET /reset-password/<token> HTTP/'
logged '"GET /api/auth/invitations/<token>/ HTTP/'
logged "\"https://$tenant/waiting-list-offer/<token>\""
logged '"GET /api/auth/invitations/accept/ HTTP/'
logged '"GET /api/?page=2&recipient=<email>&status=sent HTTP/'
echo "ok: the access log masks tokens and the searched address"
logged 'rid=0123456789ab xff="198.51.100.7"'
echo "ok: the access log carries the backend's request id and X-Forwarded-For"
# On, with both secrets and a stand-in edge list. A secret nginx could
# misread is refused before anything is written.
for bad in 'abc"; return 200; #0123456789abcdef0123456789' short; do
  if BUNNY_ORIGIN_SECRET=$bad sh /work/render_config.sh 2>/dev/null; then
    echo "FAIL: render_config.sh accepted the origin secret $bad"; exit 1
  fi
done
current=$(openssl rand -hex 32)
next=$(openssl rand -hex 32)
BUNNY_ORIGIN_SECRET=$current BUNNY_ORIGIN_SECRET_NEXT=$next sh /work/render_config.sh
check_config
# Serve it: a tenant request without an accepted secret gets its connection
# closed (curl reports 000); with either secret, or for /health/, it is
# proxied (the CI container has no backend, so 502 or the port-80 redirect).
nginx
sleep 1  # nginx's first lookup of the upstream names
expect closed "$(code $tenant /)" "tenant without a secret"
expect closed "$(code $tenant /api/ -H 'X-Origin-Secret: wrong')" "tenant with a wrong secret"
expect closed "$(code $tenant /api/ -H 'X-Origin-Secret: ')" "tenant with an empty secret"
expect served "$(code $tenant /api/ -H "X-Origin-Secret: $current")" "tenant with the secret"
expect served "$(code $tenant / -H "X-Origin-Secret: $next")" "tenant with the next secret"
expect served "$(code $tenant /health/)" "tenant /health/ without a secret"
expect served "$(code $tenant /health/ready/)" "tenant /health/ready/ without a secret"
expect closed "$(code $tenant /health/anything)" "tenant /health/anything without a secret"
expect served "$(code $FRONTEND_DOMAIN /health/)" "apex /health/ without a secret"
# Through the gate, the client is X-Forwarded-For's last address and the
# secret never reaches the backend.
upstream_headers -H "X-Origin-Secret: $current" > /tmp/on
grep -qx 'X-Real-IP: 198.51.100.7' /tmp/on || { echo "FAIL: the client IP didn't come from X-Forwarded-For"; cat /tmp/on; exit 1; }
# Django's client_ip reads the last X-Forwarded-For entry (TRUSTED_PROXY_COUNT=1).
grep -qE '^X-Forwarded-For: (.*, )?198\.51\.100\.7$' /tmp/on || { echo "FAIL: X-Forwarded-For doesn't end with the client"; cat /tmp/on; exit 1; }
if grep -qi '^X-Origin-Secret' /tmp/on; then echo "FAIL: the origin secret reached the backend"; exit 1; fi
echo "ok: gate on takes the forwarded client and drops the secret"
nginx -s stop
# The gateway's own refresh of the edge list, with the gate on: a good answer
# replaces the file, a bad one leaves it.
json_list() { seq "$2" | sed "s/.*/\"$1&\"/" | tr '\n' ',' | sed 's/^/[/; s/,$/]/'; }
json_list 198.51.100. 120 > /tmp/v4.json
json_list 2001:db8:: 30 > /tmp/v6.json
refresh() { BUNNY_ORIGIN_SECRET=$current BUNNY_EDGES_V4_SOURCE=$1 BUNNY_EDGES_V6_SOURCE=/tmp/v6.json sh /work/refresh_bunny_edges.sh; }
refresh /tmp/v4.json
[ "$(grep -c '^set_real_ip_from' /etc/nginx/bunny_edges/edges.conf)" = 150 ] || { echo "FAIL: the refreshed edge list doesn't hold the 150 addresses"; exit 1; }
kept=$(cat /etc/nginx/bunny_edges/edges.conf)
for bad in '"198.51.100.1; return 200"' '"198.51.100.0/24"' '"10.0.0.1"' '"010.0.0.1"' '"198.51.100.256"'; do
  sed "s|^\[|[$bad,|" /tmp/v4.json > /tmp/bad.json
  if refresh /tmp/bad.json 2>/dev/null; then echo "FAIL: the refresh accepted $bad"; exit 1; fi
  [ "$(cat /etc/nginx/bunny_edges/edges.conf)" = "$kept" ] || { echo "FAIL: a refused answer changed the edge list"; exit 1; }
done
json_list 198.51.100. 5 > /tmp/few.json
if refresh /tmp/few.json 2>/dev/null; then echo "FAIL: the refresh accepted five edges"; exit 1; fi
echo "ok: the gateway's edge refresh takes a good list and refuses a bad one"
