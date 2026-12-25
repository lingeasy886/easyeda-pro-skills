#!/usr/bin/env bash
set -u

case "${1:-list}" in
  list) required=() ;;
  spice) required=(ngspice) ;;
  si) required=(openEMS gerber2ems gerbv) ;;
  *) echo 'Usage: check_simulation_tools.sh [list|spice|si]' >&2; exit 2 ;;
esac

report_tool() {
  local name="$1"
  if command -v "$name" >/dev/null 2>&1; then
    printf '  [found] %-14s %s\n' "$name" "$(command -v "$name")"
  else
    printf '  [missing] %s\n' "$name"
  fi
}

echo "Environment"
printf '  OS: %s\n' "$(uname -srm 2>/dev/null || echo unknown)"

for py in python3 python; do
  if py_version="$("$py" -c 'import sys; print(".".join(map(str, sys.version_info[:3])))' 2>/dev/null)"; then break; fi
done
if [ -n "$py_version" ]; then
  printf '  Python: %s\n' "$py_version"
  "$py" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null \
    && echo "    >=3.11: yes" || echo "    >=3.11: no (check gerber2ems version requirements)"
else
  echo "  Python: missing"
fi

echo "Tool commands"
for tool in brew apt-get git cmake gerbv ngspice openEMS gerber2ems docker qucs-s; do
  report_tool "$tool"
done

if [ -d "/Applications/Qucs-S.app" ]; then
  echo "  [found] Qucs-S.app    /Applications/Qucs-S.app"
fi
if command -v docker >/dev/null 2>&1; then
  printf '  Docker: %s\n' "$(docker --version 2>/dev/null || echo 'CLI found; daemon/version not verified')"
fi

cat <<'EOF'

Suggested path
  - Circuit-level SPICE: installed ngspice or Qucs-S.
  - Gerber-based SI/EM: Linux/Docker with openEMS + gerber2ems; verify the example before a real design.
  - macOS: Homebrew openEMS formula was marked broken by upstream docs; prefer a maintained container/Linux environment or follow current upstream source build instructions.
  - Full IBIS/AMI/SerDes sign-off: commercial SI solver and qualified models are still required.
This script only inspects the environment; it does not install packages or change the PCB.
EOF

status=0
for tool in "${required[@]}"; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    echo "Required command missing: $tool" >&2
    status=1
  fi
done
exit "$status"
