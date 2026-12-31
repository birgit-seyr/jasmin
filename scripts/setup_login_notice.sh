#!/usr/bin/env bash
# =============================================================================
# setup_login_notice.sh — a push message for a login to this server.
#
# Every SSH login and every login at the provider's console (LISH) sends
# "Login on <host>: <user> from <address>" to an ntfy topic, usually within
# seconds. The same user from the same address normally sends one message per
# twelve hours, so a day of deploys isn't thirty of them. A copied key used from
# another address is told at once. Not told: one used from the owner's own
# address, or a second console login, within the twelve hours. The message goes
# out in the background, so an intruder with sudo who expects it can stop it.
#
# Run once, on the server, after bootstrap-server.sh; safe to re-run, which
# also changes the topic:
#   sudo ./scripts/setup_login_notice.sh
# It asks for the topic's address, e.g. https://ntfy.sh/<long random name>. The
# address works like a password, so it is typed at a prompt, not as part of the
# command, and stored readable by root only. Whoever runs the ntfy server can
# read the messages.
#
# A message that can't be sent never delays or refuses a login: it leaves a
# line in the journal (journalctl -t jasmin-login-notice).
#
# To remove it:
#   sudo pam-auth-update --disable jasmin-login-notice
#   sudo rm /usr/share/pam-configs/jasmin-login-notice \
#       /usr/local/sbin/jasmin-login-notice /etc/jasmin-login-notice-url
# =============================================================================
set -euo pipefail

if [ "$(id -u)" != "0" ]; then
    echo "❌ Run as root: sudo $0" >&2
    exit 1
fi

notice=/usr/local/sbin/jasmin-login-notice
url_file=/etc/jasmin-login-notice-url
profile=/usr/share/pam-configs/jasmin-login-notice

if [ -t 0 ]; then
    read -rs -p "ntfy topic address (not shown): " url
    echo
else
    read -r url || true
fi
if ! [[ "$url" =~ ^https://[A-Za-z0-9.-]+(:[0-9]+)?/[A-Za-z0-9_-]{16,64}$ ]]; then
    echo "❌ Expected https://<server>/<topic>, the topic 16 to 64 letters, digits, - or _." >&2
    exit 1
fi
(umask 077 && printf '%s\n' "$url" > "$url_file")
chmod 600 "$url_file"

cat > "$notice" <<'EOF'
#!/bin/sh
# Installed by jasmin's scripts/setup_login_notice.sh. pam_exec runs it as root
# when a session opens, with the login in PAM_* variables.
PATH=/usr/sbin:/usr/bin:/sbin:/bin
[ "${PAM_TYPE:-}" = open_session ] || exit 0
# Not sudo -i, su or systemd's own user sessions.
case "${PAM_SERVICE:-}" in sshd|login) ;; *) exit 0 ;; esac

user="${PAM_USER:-unknown}"
from="${PAM_RHOST:-the console}"
seen=/run/jasmin-login-notice
mkdir -p -m 700 "$seen"
stamp="$seen/$(printf '%s %s' "$user" "$from" | sha256sum | cut -c1-64)"
[ -z "$(find "$stamp" -mmin -720 2>/dev/null)" ] || exit 0

# In the background and in a session of its own: the login doesn't wait, and
# closing it at once doesn't stop the message. The address goes in through
# stdin, as a command line is readable by every account. Only ntfy's own answer
# counts as sent: curl also succeeds on a redirect or another site's page.
export user from stamp
setsid sh -c '
    if printf "url = \"%s\"\n" "$(cat /etc/jasmin-login-notice-url)" \
        | curl --config - -fsS --max-time 10 --retry 3 \
            -H "Title: Server login" -H "Priority: high" \
            -d "Login on $(hostname): $user from $from" \
        | grep -q "\"event\":\"message\""; then
        touch "$stamp"
    else
        logger -t jasmin-login-notice -p auth.err \
            "no message sent for the login of $user from $from"
    fi
' </dev/null >/dev/null 2>&1 &
exit 0
EOF
chmod 755 "$notice"

# A profile of its own, not a line in /etc/pam.d/sshd: that file belongs to
# openssh-server, and unattended-upgrades holds back a package whose changed
# configuration file it would have to ask about. "optional" lets the login
# through whatever the script does.
cat > "$profile" <<'EOF'
Name: jasmin: push message for a login to the server
Default: yes
Priority: 0
Session-Interactive-Only: yes
Session-Type: Additional
Session:
	optional	pam_exec.so quiet /usr/local/sbin/jasmin-login-notice
EOF
DEBIAN_FRONTEND=noninteractive pam-auth-update --enable jasmin-login-notice
if ! grep -q "pam_exec.so quiet $notice" /etc/pam.d/common-session; then
    echo "❌ pam-auth-update left /etc/pam.d/common-session alone, probably because it was edited by hand. No message will be sent." >&2
    exit 1
fi
# The next login sends a message to the topic just entered, whatever was sent
# before.
rm -rf /run/jasmin-login-notice

echo "✅ Installed. Keep this session open, log in from a second terminal, and check that the message arrives."
