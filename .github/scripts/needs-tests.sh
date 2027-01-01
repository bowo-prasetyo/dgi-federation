#!/usr/bin/env bash
# Reads the paths a pull request changes, one a line, and prints "false" if all of them are documents that no
# test reads, and else "true". The guide for joining is run by one (ADR 0020 §3.1 item 6). With no paths something went wrong, and everything is tested.
set -euo pipefail
paths=0
while IFS= read -r path; do
  paths=$((paths + 1))
  case "$path" in
    docs/join/*) echo true; exit 0 ;;
    docs/*.md | README.md | CONTRIBUTING.md | SECURITY.md) ;;
    *) echo true; exit 0 ;;
  esac
done
if [ "$paths" -gt 0 ]; then echo false; else echo true; fi
