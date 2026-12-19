#!/bin/sh
# Fail-closed: profil chroniony ROS wymaga keystore; brak = brak kontroli zdalnej.
set -eu
if [ "${UGV_PROTECTED_PROFILE:-0}" = "1" ]; then
  [ "${ROS_SECURITY_ENABLE:-}" = "true" ] || { echo "ROS_SECURITY_ENABLE != true"; exit 1; }
  [ "${ROS_SECURITY_STRATEGY:-}" = "Enforce" ] || { echo "STRATEGY != Enforce"; exit 1; }
  [ -d "${ROS_SECURITY_KEYSTORE:-/nonexistent}" ] || { echo "brak keystore SROS2"; exit 1; }
fi
echo "profil SROS2 OK"
