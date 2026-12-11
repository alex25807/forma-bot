#!/bin/sh
# Daily SQLite copy. Without this, deleting the VDS loses payments and profiles.
set -e
SRC="${DATABASE_PATH:-/var/lib/forma/forma.db}"
DEST_DIR="${FORMA_BACKUP_DIR:-/var/lib/forma/backup}"
mkdir -p "$DEST_DIR"
if [ ! -f "$SRC" ]; then
  echo "No database at $SRC" >&2
  exit 1
fi
cp "$SRC" "$DEST_DIR/forma-$(date +%F).db"
# Keep two weeks of copies.
find "$DEST_DIR" -name 'forma-*.db' -mtime +14 -delete
