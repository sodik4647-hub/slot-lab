#!/bin/sh
# Start Slot Lab from the unpacked folder; nothing is installed or opened automatically.
set -eu

app_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
python=${SLOT_LAB_PYTHON:-python3}
if ! command -v "$python" >/dev/null 2>&1; then
    printf '%s\n' 'Slot Lab requires Python 3.9 or later and available timezone data.' >&2
    exit 127
fi

case "${1:-}" in
    --help|-h|inspect-backup|restore-backup)
        exec "$python" -B "$app_dir/server.py" "$@"
        ;;
esac
for option in "$@"; do
    case "$option" in
        --db|--db=*|--data|--data=*)
            exec "$python" -B "$app_dir/server.py" --port 0 "$@"
            ;;
    esac
done

umask 077
case "$(uname -s)" in
    Darwin) slot_data="$HOME/Library/Application Support/Slot Lab" ;;
    *) slot_data="${XDG_DATA_HOME:-$HOME/.local/share}/slot-lab" ;;
esac
mkdir -p "$slot_data"
exec "$python" -B "$app_dir/server.py" --db "$slot_data/workspace.json" --port 0 "$@"
