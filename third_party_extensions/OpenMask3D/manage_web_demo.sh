#!/usr/bin/env bash
set -euo pipefail
TASK_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
TASK_PYTHON="${OPENMASK3D_PYTHON:-python}"
cd "${TASK_ROOT}"
exec "${TASK_PYTHON}" -u -B -m web_demo.service "$@"
