#!/bin/sh
# Bramka profilu chronionego SROS2 (CYBER-1, fail-closed).
#
# Wywoływana jako ExecStartPre usług systemd PRZED startem węzłów:
#   check_sros2_profile.sh [/enclave ...]
# Bez argumentów sprawdza komplet enclave UGV. Brak kluczy/artefaktów
# = exit != 0 = usługa nie startuje = brak sterowania (żadnego cichego
# fallbacku do otwartego ROS).
#
# Tryb chroniony włącza UGV_PROTECTED_PROFILE=1 (ustawiają unity
# systemd) albo samo ROS_SECURITY_ENABLE=true. Poza profilem
# chronionym (dev/symulacja na hoście) skrypt tylko ostrzega.
set -eu

ENCLAVES="${*:-/ugv_bridge /ugv_missions /ugv_perception /nav2 /slam /ekf /sensors /description}"

if [ "${UGV_PROTECTED_PROFILE:-0}" != "1" ] && \
   [ "${ROS_SECURITY_ENABLE:-}" != "true" ]; then
  echo "UWAGA: profil niechroniony (dev/sym) — SROS2 wyłączone," \
       "sterowanie zdalne niedozwolone" >&2
  exit 0
fi

fail() { echo "SROS2 FAIL-CLOSED: $1 — brak sterowania" >&2; exit 1; }

[ "${ROS_SECURITY_ENABLE:-}" = "true" ] || \
  fail "ROS_SECURITY_ENABLE != true przy profilu chronionym"
[ "${ROS_SECURITY_STRATEGY:-}" = "Enforce" ] || \
  fail "ROS_SECURITY_STRATEGY != Enforce (Permissive nie chroni)"
KEYSTORE="${ROS_SECURITY_KEYSTORE:-}"
[ -n "$KEYSTORE" ] || fail "brak ROS_SECURITY_KEYSTORE"
[ -d "$KEYSTORE" ] || fail "brak katalogu keystore: $KEYSTORE"
[ -f "$KEYSTORE/public/ca.cert.pem" ] || \
  fail "brak public/ca.cert.pem w keystore"
[ -f "$KEYSTORE/public/governance.p7s" ] || \
  fail "brak public/governance.p7s (generate_artifacts niewykonane?)"

for enclave in $ENCLAVES; do
  dir="$KEYSTORE/enclaves$enclave"
  [ -d "$dir" ] || fail "brak enclave $enclave w keystore ($dir)"
  [ -f "$dir/cert.pem" ] || fail "brak cert.pem enclave $enclave"
  [ -f "$dir/key.pem" ] || fail "brak key.pem enclave $enclave"
  [ -f "$dir/permissions.p7s" ] || \
    fail "brak permissions.p7s enclave $enclave (polityka niewdrożona)"
done

echo "profil SROS2 OK (Enforce, keystore=$KEYSTORE, enclave:$ENCLAVES)"
