#!/usr/bin/env bash
set -euo pipefail
TASK_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
TASK_PYTHON="${OPENMASK3D_PYTHON:-python}"
cd "${TASK_ROOT}"
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-3}"
exec "${TASK_PYTHON}" -u -B -m custom_scenes.runner "$@"
