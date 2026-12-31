# Image for the nightly encrypted backup container (database dump, media
# archive and the copies of the app's log).
#
# postgres:18-alpine provides the pg_dump client (matching the 18 server) plus
# busybox crond/gzip/coreutils; gnupg adds the AES256 symmetric encryption that
# backup.sh pipes through. The postgres ENTRYPOINT is overridden so this runs
# pg_dump as a CLIENT against the `postgres` service over jasmin-net — it never
# starts a database server of its own.
FROM postgres:18-alpine

# gnupg: AES256 symmetric encryption piped through backup.sh.
# rclone: optional off-host push (scaffold) — used only when RCLONE_REMOTE is
#         set; harmless to ship otherwise.
RUN apk add --no-cache gnupg rclone

# The security fixes Alpine has shipped since the base image was published, the
# two packages above included. deploy.sh passes the day, which is part of this
# step's cache key: the first build of a day installs them again instead of
# reusing an older layer.
ARG SYSTEM_PACKAGES_DATE=""
RUN apk upgrade --no-cache

COPY backup.sh /usr/local/bin/backup.sh
RUN chmod +x /usr/local/bin/backup.sh

ENTRYPOINT ["/usr/local/bin/backup.sh"]
