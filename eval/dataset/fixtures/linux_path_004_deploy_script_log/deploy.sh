#!/bin/sh
set -eu

HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
touch /var/log/tracepilot/deploy.log
echo "deployed" >> /var/log/tracepilot/deploy.log
