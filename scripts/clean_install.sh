#!/usr/bin/env bash
# T02: build the wheel, install it into a fresh environment without any package index and run the
# worked example from outside the source tree. HTTP proxies point at a closed port so an attempted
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
"${offline[@]}" uv pip install --quiet --python "$work/venv/bin/python" --no-index "$work"/dist/*.whl

cd "$work"
"${offline[@]}" "$work/venv/bin/python" - <<'PY'
import lacunary
assert "site-packages" in lacunary.__file__, lacunary.__file__
print(f"installed lacunary {lacunary.__version__} from {lacunary.__file__}")
PY
"${offline[@]}" "$work/venv/bin/python" "$root/examples/amendment_review.py" "$work/review.db" >/dev/null
