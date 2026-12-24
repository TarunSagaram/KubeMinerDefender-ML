# Shared settings, sourced by the other scripts
export PATH="$HOME/.local/bin:$PATH"
PROFILE=cryptojack
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
k() { kubectl --context "$PROFILE" "$@"; }
