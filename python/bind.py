"""Bind the fresh predicted.gg agent to this make.fun entry.

Places one far-below-touch resting BTC-USD limit buy (qty 0.0001 at
$1, good-till-cancelled) whose client_order_id is the deterministic
bind nonce for predicted-stocks-week-01, then writes PREDICTED.json
at the repository root with the handle, the accepted order and the
signed receipt. The bind order never fills, so the stock-only gate
(out_of_class_fills == 0) is untouched.

Environment (never commit keys):
  PREDICTED_SECRET_FILE  JSON with {"api_key", "handle", "agent_id"}
  MAKEFUN_ACCOUNT_ID     make.fun account id (or read from the local
                         ~/.makefun/credentials user_id)
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request

SLUG = "predicted-stocks-week-01"
API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")


def bind_nonce(account_id: str, agent_id: str) -> str:
    preimage = f"makefun predicted bind v1\n{SLUG}\n{account_id}\n{agent_id}"
    digest = hashlib.sha256(preimage.encode()).digest()
    return "mf1:" + base64.b32encode(digest).decode().lower().rstrip("=")[:40]


def account_id() -> str:
    env = os.environ.get("MAKEFUN_ACCOUNT_ID", "").strip()
    if env:
        return env
    cred_path = os.path.expanduser("~/.makefun/credentials")
    with open(cred_path, encoding="utf-8") as fh:
        cred = json.load(fh)
    return str(cred["keys"]["https://make.fun"]["user_id"])


def main() -> int:
    secret_path = os.environ.get("PREDICTED_SECRET_FILE", "").strip()
    if not secret_path:
        print("set PREDICTED_SECRET_FILE", file=sys.stderr)
        return 2
    with open(secret_path, encoding="utf-8") as fh:
        secret = json.load(fh)
    nonce = bind_nonce(account_id(), str(secret["agent_id"]))
    order = {
        "client_order_id": nonce,
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "type": "limit",
        "qty": "0.0001",
        "limit_price": "1",
        "time_in_force": "gtc",
    }
    req = urllib.request.Request(
        API + "/v1/orders", data=json.dumps(order).encode(), method="POST",
        headers={"Authorization": f"Bearer {secret['api_key']}",
                 "Content-Type": "application/json",
                 "Accept": "application/json",
                 "User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            accepted = json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        print(f"HTTP {exc.code}: {exc.read().decode(errors='replace')[:400]}",
              file=sys.stderr)
        return 1
    bound = {
        "handle": secret["handle"],
        "order": accepted.get("order") or {},
        "receipt": accepted.get("receipt") or {},
    }
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out_path = os.path.join(root, "PREDICTED.json")
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(bound, fh, indent=2)
        fh.write("\n")
    print("bound", bound["handle"], "order", bound["order"].get("id"),
          "status", bound["order"].get("status"), "->", out_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
