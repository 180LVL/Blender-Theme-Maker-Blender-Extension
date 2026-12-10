#!/usr/bin/env bash
# Usage: tests/run_tests.sh "/path/to/blender" [profile_dir]
# Builds the extension, installs it into a throwaway Blender profile
# (BLENDER_USER_RESOURCES) and runs the background test suite.
# Your real Blender configuration is never read or written.
set -e
B="$1"
SP="${2:-${TMPDIR:-/tmp}/btm_test_profile}"
cd "$(dirname "$0")/.."
rm -rf "$SP" dist && mkdir -p "$SP" dist
export BLENDER_USER_RESOURCES="$SP"
"$B" -b --factory-startup --command extension build --source-dir . --output-dir dist
"$B" -b --factory-startup --command extension install-file -r user_default -e dist/blender_theme_maker-*.zip
"$B" -b --python-exit-code 1 --python tests/test_background.py || FAIL=1
"$B" -b --python-exit-code 1 --python tests/test_studio.py || FAIL=1
"$B" -b --python-exit-code 1 --python tests/test_features22.py || FAIL=1
exit ${FAIL:-0}
