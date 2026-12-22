#!/usr/bin/env bash
# T02: build the wheel, install it offline (dependencies from the local uv cache only), then run the
# worked example and the baseline evaluation against the installed package. HTTP proxies point at a closed port so an attempted
# download fails loudly. This shows the base package installs and runs offline; it is not a network
# sandbox.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

uv build --wheel --out-dir "$work/dist" "$root" >/dev/null
offline=(env http_proxy=http://127.0.0.1:9 https_proxy=http://127.0.0.1:9
         HTTP_PROXY=http://127.0.0.1:9 HTTPS_PROXY=http://127.0.0.1:9 UV_OFFLINE=1)
"${offline[@]}" uv venv --quiet --python 3.11 "$work/venv"
"${offline[@]}" uv pip install --quiet --offline --python "$work/venv/bin/python" "$work"/dist/*.whl

cd "$work"
"${offline[@]}" "$work/venv/bin/python" - <<'PY'
import lacunary
assert "site-packages" in lacunary.__file__, lacunary.__file__
from lacunary.adapters.contract import schema
assert schema()["$id"].endswith("/fact/1")  # package data shipped; jsonschema not required
print(f"installed lacunary {lacunary.__version__} from {lacunary.__file__}")
PY
"${offline[@]}" "$work/venv/bin/python" "$root/examples/amendment_review.py" "$work/review.db" >/dev/null
# The console script is installed and reads what the example wrote.
"${offline[@]}" "$work/venv/bin/lacunary" doctor --store "sqlite:///$work/review.db" \
  --scope demo/synthetic/portfolio >/dev/null

# The evaluation package sits beside src/, so running from the root imports lacunary from the wheel.
cd "$root"
"${offline[@]}" "$work/venv/bin/python" -c "import lacunary, sys; sys.exit('site-packages' not in lacunary.__file__)"
"${offline[@]}" "$work/venv/bin/python" -m evaluation.run_baseline --out "$work/baseline.json" >/dev/null
