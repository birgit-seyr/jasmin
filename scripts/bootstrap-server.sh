#!/usr/bin/env bash
# =============================================================================
# bootstrap-server.sh — one-shot hardening for a fresh Ubuntu 24.04 Linode.
#
# Idempotent: safe to re-run. Sets up a new server:
#   1. create a non-root sudo user (key-login, passwordless sudo)
#   2. copy root's SSH key to that user
#   3. install Docker Engine + compose plugin
#   4. unattended-upgrades (auto security patches, Docker's packages included,
#      at 23:05, with a reboot at 23:35 in a night one needs it), journald
#      retention for container logs (1 year, 4 GB), and optional Ubuntu Pro
#      Livepatch (live kernel CVE patches, no reboot) when UBUNTU_PRO_TOKEN is set
#   5. fail2ban (ban brute-force SSH)
#   6. ufw (allow SSH/80/443, deny the rest) — host ports only; it does not
#      filter ports Docker publishes, so the Linode Cloud Firewall is the perimeter
#   7. SSH hardening (key-only, no root login), checked against what sshd
#      reports — SKIPPED if the new user has no authorized_keys yet, so it can
#      never lock you out
#
# Run as root on the box:
#   ssh root@<server-ip>
#   git clone <repo> jasmin-platform && cd jasmin-platform    # or scp this file
#   ./scripts/bootstrap-server.sh --user bia
# For Livepatch, hand the Ubuntu Pro token over first, typed at a prompt and
# not as part of a command, which the shell history would keep:
#   read -rs UBUNTU_PRO_TOKEN && export UBUNTU_PRO_TOKEN
#
# ESCAPE HATCH: if SSH ever breaks, Linode's Lish web console (Cloud Manager →
# your Linode → "Launch LISH Console") always gets you in to fix it.
# =============================================================================
set -euo pipefail

NEW_USER=""
HARDEN_SSH=1
PRO_TOKEN="${UBUNTU_PRO_TOKEN:-}"

while [ $# -gt 0 ]; do
    case "$1" in
        --user) NEW_USER="${2:?}"; shift 2 ;;
        --no-ssh-harden) HARDEN_SSH=0; shift ;;
        --pro-token) PRO_TOKEN="${2:?}"; shift 2 ;;
        -h|--help) grep '^#' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "Unknown argument: $1" >&2; exit 2 ;;
    esac
done

if [ "$(id -u)" != "0" ]; then
    echo "❌ Run as root (you're on a fresh box): ssh root@<ip>, then re-run." >&2
    exit 1
fi
if [ -z "$NEW_USER" ] && [ -t 0 ]; then
    read -r -p "Non-root username to create (e.g. bia): " NEW_USER
fi
: "${NEW_USER:?--user is required}"

log() { echo "[bootstrap] $*"; }

# ── 1. non-root sudo user ────────────────────────────────────────────────────
if id "$NEW_USER" >/dev/null 2>&1; then
    log "user '$NEW_USER' already exists — skipping create"
else
    log "creating user '$NEW_USER'"
    adduser --disabled-password --gecos "" "$NEW_USER"
fi
usermod -aG sudo "$NEW_USER"
# Passwordless sudo so key-only login can still run sudo (no password exists).
# Single-admin box behind key-only SSH + firewall; tighten later if you add ops.
printf '%s ALL=(ALL) NOPASSWD:ALL\n' "$NEW_USER" > "/etc/sudoers.d/90-${NEW_USER}"
chmod 440 "/etc/sudoers.d/90-${NEW_USER}"
visudo -cf "/etc/sudoers.d/90-${NEW_USER}" >/dev/null

# ── 2. copy root's SSH key to the new user ───────────────────────────────────
USER_HOME="$(getent passwd "$NEW_USER" | cut -d: -f6)"
if [ -s /root/.ssh/authorized_keys ]; then
    log "copying root's authorized_keys to $NEW_USER"
    install -d -m 700 -o "$NEW_USER" -g "$NEW_USER" "${USER_HOME}/.ssh"
    install -m 600 -o "$NEW_USER" -g "$NEW_USER" \
        /root/.ssh/authorized_keys "${USER_HOME}/.ssh/authorized_keys"
else
    log "WARN: /root/.ssh/authorized_keys is missing/empty — add your key to"
    log "      ${USER_HOME}/.ssh/authorized_keys before SSH hardening runs."
fi

export DEBIAN_FRONTEND=noninteractive
log "apt update"
apt-get update -qq

# ── 3. Docker Engine + compose plugin ────────────────────────────────────────
if command -v docker >/dev/null 2>&1; then
    log "docker already installed — skipping"
else
    log "installing Docker (get.docker.com)"
    curl -fsSL https://get.docker.com | sh
fi
usermod -aG docker "$NEW_USER"

# ── 4 + 5. unattended-upgrades + fail2ban ────────────────────────────────────
log "installing unattended-upgrades + fail2ban, and jq for update.sh"
apt-get install -y -qq unattended-upgrades fail2ban jq
cat > /etc/apt/apt.conf.d/20auto-upgrades <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
EOF
# A fix to the kernel, glibc or openssl takes effect only after a reboot, which
# an upgrade asks for through /var/run/reboot-required. Reboot then, at 23:35
# by this server's clock. With that clock on UTC it is 00:35 or 01:35 in
# Europe/Berlin: before the nightly jobs (02:15 to 07:00 in TIME_ZONE) and the
# backup (02:00 UTC), whether TIME_ZONE is Europe/Berlin or UTC, and off the
# minutes the ten-, fifteen- and thirty-minute jobs start on. The containers
# come back by themselves (restart: unless-stopped); the outage is a minute or
# two, and only in a night an upgrade needs it. The backup container writes
# one extra dump and media archive when it comes back, as its last ones are
# then more than 20 hours old.
cat > /etc/apt/apt.conf.d/52jasmin-auto-reboot <<'EOF'
Unattended-Upgrade::Automatic-Reboot "true";
Unattended-Upgrade::Automatic-Reboot-Time "23:35";
EOF
# Docker's packages come from Docker's own apt repository, which Ubuntu's list
# of origins leaves out; this adds it. New major versions are taken too: a pin
# to one major would stop the updates without a sign once only the next major
# gets fixes.
cat > /etc/apt/apt.conf.d/53jasmin-docker-updates <<'EOF'
Unattended-Upgrade::Origins-Pattern { "origin=Docker"; };
EOF
# The hour these upgrades run at is set after step 6.
systemctl enable --now unattended-upgrades >/dev/null 2>&1 || true
systemctl enable --now fail2ban >/dev/null 2>&1 || true

# ── 4a. journald: container logs that survive deploys ────────────────────────
# docker-compose.yml sends every container's log to the systemd journal. Keep
# it on disk for a year (the auth and security log retention), at most 4 GB.
# The rate limit is journald's default, written down so that it is a decision:
# past it journald drops lines and notes how many, which slows a flood of
# refused requests in filling the 4 GB; switched off, the flood rewrites the
# journal as fast as it arrives. All containers share the one limit, as Docker
# sends their lines as a single systemd service, so a flood at the gateway also
# drops the others' lines. The app's own don't depend on either: backend and
# huey also write them to a file per day that the backup container copies
# off-host.
log "configuring journald retention for container logs"
install -d -m 755 /etc/systemd/journald.conf.d
cat > /etc/systemd/journald.conf.d/90-jasmin.conf <<'EOF'
[Journal]
Storage=persistent
SystemMaxUse=4G
MaxRetentionSec=1year
RateLimitIntervalSec=30s
RateLimitBurst=10000
EOF
systemctl restart systemd-journald

# ── 4b. Ubuntu Pro Livepatch (live kernel CVE patches, no reboot) ─────────────
# unattended-upgrades installs kernel security fixes but they only take effect
# after a reboot; Livepatch applies them to the RUNNING kernel. Optional — needs
# a free Ubuntu Pro token (covers up to 5 machines):
# https://ubuntu.com/pro/dashboard . Pass it in UBUNTU_PRO_TOKEN, set as the
# header shows (--pro-token <token> works too, and stays in the shell history).
# Skipped (with a note) when absent, so bootstrap still succeeds without one.
# Idempotent: an already-attached box skips re-attaching.
if [ -n "$PRO_TOKEN" ]; then
    log "attaching Ubuntu Pro + enabling Livepatch"
    if pro status --format json 2>/dev/null | grep -q '"attached": *true'; then
        log "  already attached — skipping pro attach"
    else
        pro attach "$PRO_TOKEN" >/dev/null 2>&1 \
            || log "  WARN: pro attach failed (bad/expired token?) — continuing without Livepatch"
    fi
    pro enable livepatch --assume-yes >/dev/null 2>&1 || true
    canonical-livepatch status 2>/dev/null | sed 's/^/  /' | head -4 || true
else
    log "no --pro-token / UBUNTU_PRO_TOKEN — skipping Livepatch (kernel patches"
    log "     still install via unattended-upgrades but need a reboot to activate)"
fi

# ── 6. ufw firewall (allow SSH/80/443, deny rest) ────────────────────────────
# ufw guards only what listens on the host itself, such as sshd. Docker writes
# its own iptables rules for a container's published ports, and they are
# matched before ufw's, so a port in a compose `ports:` list is reachable from
# the internet whatever ufw says. The Linode Cloud Firewall in front of the box
# is what drops everything but 80/443 (and limits SSH to a known source); a
# container port meant only for this machine binds to 127.0.0.1.
log "configuring ufw"
apt-get install -y -qq ufw
ufw allow OpenSSH        >/dev/null
ufw allow 80/tcp         >/dev/null
ufw allow 443/tcp        >/dev/null
ufw default deny incoming  >/dev/null
ufw default allow outgoing >/dev/null
ufw --force enable       >/dev/null

# ── 6a. the hour of the automatic upgrades ───────────────────────────────────
# An upgrade of docker-ce restarts the Docker daemon and with it every
# container, a minute or two of outage. So all upgrades are installed at 23:05,
# ahead of the reboot at 23:35 (step 4), and not between 06:00 and 07:00,
# Ubuntu's default, which the empty OnCalendar= clears.
# "live-restore" in daemon.json would keep the containers running through it,
# but on the old runtime until their next start, and Docker doesn't support it
# across major versions.
# Written only here, after the last apt step: the new hour can start an upgrade
# run at once, which then holds the apt lock, and any reload of systemd applies
# it, the one in "systemctl enable" included.
install -d -m 755 /etc/systemd/system/apt-daily-upgrade.timer.d
cat > /etc/systemd/system/apt-daily-upgrade.timer.d/90-jasmin.conf <<'EOF'
[Timer]
OnCalendar=
OnCalendar=23:05
RandomizedDelaySec=0
EOF
systemctl daemon-reload
systemctl restart apt-daily-upgrade.timer

# ── 7. SSH hardening (guarded) ───────────────────────────────────────────────
if [ "$HARDEN_SSH" -eq 1 ]; then
    if [ -s "${USER_HOME}/.ssh/authorized_keys" ]; then
        log "hardening SSH (key-only, no root login)"
        # sshd keeps the first value it reads for a keyword and reads the
        # drop-ins in name order, so this one sorts before every other: an
        # image's 50-cloud-init.conf with "PasswordAuthentication yes" wins
        # over a file named 99-….
        hardening=/etc/ssh/sshd_config.d/00-jasmin-hardening.conf
        cat > "$hardening" <<'EOF'
PasswordAuthentication no
PermitRootLogin no
PubkeyAuthentication yes
EOF
        if ! sshd -t; then
            rm -f "$hardening"
            echo "❌ sshd refuses its configuration (above) — hardening drop-in removed, SSH is NOT hardened." >&2
            exit 1
        fi
        # sshd -t checks the syntax only; sshd -T prints the values sshd will
        # use, whichever file set them.
        effective="$(sshd -T)"
        for keyword in passwordauthentication permitrootlogin; do
            if ! grep -qx "${keyword} no" <<< "$effective"; then
                echo "❌ SSH is NOT hardened: sshd reports '$(grep "^${keyword} " <<< "$effective" || echo "${keyword} unset")'." >&2
                echo "   Another file sets it first: grep -rniE '(include|match|${keyword})' /etc/ssh/sshd_config /etc/ssh/sshd_config.d" >&2
                exit 1
            fi
        done
        # A server set up earlier has the same values under this name.
        rm -f /etc/ssh/sshd_config.d/99-jasmin-hardening.conf
        systemctl restart ssh || systemctl restart sshd
        log "SSH hardened. Open a NEW terminal and confirm: ssh ${NEW_USER}@<ip>"
    else
        log "WARN: skipping SSH hardening — $NEW_USER has no authorized_keys."
        log "      Add your key, then re-run to harden (avoids lock-out)."
    fi
fi

echo ""
echo "✅ Server bootstrapped."
echo "   • Log in from now on as:  ssh ${NEW_USER}@<server-ip>"
echo "   • Log out + back in once so the 'docker' group applies to ${NEW_USER}."
echo "   • Optional: sudo ./scripts/setup_login_notice.sh sends a push message for a login to this server"
echo "   • Then: cd into the repo, restore .env from the password manager, then run scripts/deploy.sh"
echo "   • Escape hatch if SSH breaks: Linode Cloud Manager → Launch LISH Console"
