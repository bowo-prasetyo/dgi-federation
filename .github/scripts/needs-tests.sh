#!/usr/bin/env bash
# Reads the paths a pull request changes, one a line, and prints "false" if all of them are documents, which no
# test reads, and else "true". With no paths something went wrong, and everything is tested.
set -euo pipefail
paths=0
while IFS= read -r path; do
  paths=$((paths + 1))
  case "$path" in
    docs/*.md | README.md) ;;
    *) echo true; exit 0 ;;
  esac
done
if [ "$paths" -gt 0 ]; then echo false; else echo true; fi
