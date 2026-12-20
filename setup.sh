#!/usr/bin/env bash
# Run with Git Bash on Windows; this does not activate the parent shell.
(
  cd -- "$(dirname -- "${BASH_SOURCE[0]}")" || exit 1
  py -3.13 -EB setup_project.py "$@"
)
