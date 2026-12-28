#!/bin/bash
# Make the keys and the admin password that are missing. Existing files never change.
#
#   tools/keys.sh [DIR]      default local/prototype-keys/ (gitignored)
#
#   server-key.pem   signs every answer; the server needs it
#   server-pub.pem   checks the answers; the installer puts it on the Kindle
#   admin-password   for the giver's page, user "admin"; the server needs it
#   master-key.pem   signs releases of app and cards; stays on the giver's laptop, with a copy in
#                    a password manager, and never goes to a server
#   master-pub.pem   checks the releases; the installer puts it on the Kindle
set -euo pipefail

TOOLS="$(dirname "$(realpath "$0")")"
KEYS="$(realpath -m "${1:-$TOOLS/../local/prototype-keys}")"
umask 077
mkdir -p "$KEYS"
chmod 700 "$KEYS"

for name in server master; do
    if [ ! -f "$KEYS/$name-key.pem" ]; then
        # A laptop that only installs has just this half. A new pair would lock the Kindles out.
        if [ -f "$KEYS/$name-pub.pem" ]; then
            echo "keys.sh: $KEYS has $name-pub.pem without $name-key.pem; copy that from where it was made" >&2
            exit 1
        fi
        openssl ecparam -name prime256v1 -genkey -noout -out "$KEYS/$name-key.pem"
    fi
    if [ ! -f "$KEYS/$name-pub.pem" ]; then
        openssl ec -in "$KEYS/$name-key.pem" -pubout -out "$KEYS/$name-pub.pem" 2>/dev/null
        chmod 644 "$KEYS/$name-pub.pem"
    fi
done
if [ ! -f "$KEYS/admin-password" ]; then
    openssl rand -hex 12 >"$KEYS/admin-password"
fi
ls -l "$KEYS"
