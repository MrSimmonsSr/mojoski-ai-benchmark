#!/usr/bin/env bash
# Run with Git Bash on Windows or a native Unix shell.
(
  cd -- "$(dirname -- "${BASH_SOURCE[0]}")" || exit 1
  if [[ "$(uname -s)" == "Linux" || "$(uname -s)" == "Darwin" ]]; then
    python3.13 -EB setup_project.py "$@"
  else
    py -3.13 -EB setup_project.py "$@"
  fi
)
