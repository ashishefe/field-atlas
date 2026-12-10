#!/bin/sh
# Makes field-atlas.zip, the file people upload to Claude.
set -e
cd "$(dirname "$0")/../skill"
rm -f ../field-atlas.zip
zip -qr ../field-atlas.zip field-atlas -x '*/__pycache__/*' -x '*.pyc' -x '*/.DS_Store'
echo "Made field-atlas.zip"
