#!/usr/bin/env bash
# Upload the service to a GPU box, without secrets or recordings.
# Usage: bash deploy/vast/upload.sh HOST PORT
#        bash deploy/vast/upload.sh --list   (only print the files)
# Sends git's files minus the deny list below.
set -euo pipefail
cd "$(dirname "$0")/../.."

list_files() {
  git ls-files -z --cached --others --exclude-standard \
    | grep -zv -E \
        -e '^(experiments|runs|models/cache|eval/data|\.venv[^/]*|\.model-cache)/' \
        -e '^(ssh|ssh\.pub)$' \
        -e '(^|/)(id_[^/]*|[^/]*\.pem|[^/]*\.key|[^/]*\.env)$' \
        -e '(^|/)(__pycache__|\.pytest_cache)/'
}

if [ "${1:-}" = "--list" ]; then
  list_files | tr '\0' '\n'
  exit 0
fi

HOST="${1:?host}"; PORT="${2:?ssh port}"
list_files \
  | tar --null -T - -czf - \
  | ssh -p "$PORT" -i "${SSH_KEY:-$HOME/.ssh/vast_ed25519}" -o StrictHostKeyChecking=accept-new "root@$HOST" \
      "mkdir -p /root/work/speaking-service && tar -xzf - -C /root/work/speaking-service"
echo "uploaded. Next: ssh in and run deploy/vast/setup_instance.sh"
