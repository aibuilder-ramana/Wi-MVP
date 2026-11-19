"""One-time Dynamic Client Registration (RFC 7591) against Swiggy's
Builders Club auth server - run ONCE to get a client_id, then set
SWIGGY_CLIENT_ID (on wi-web-service, which owns the OAuth connect/
callback routes) and re-run nothing else. See wi_common/swiggy/
oauth.py's register_client() for what this actually sends.

Usage:
  python scripts/register_swiggy_client.py \\
      --redirect-uri https://beta.getwi.app/auth/swiggy/callback \\
      --redirect-uri http://localhost:8003/auth/swiggy/callback \\
      [--dry-run]

Pass every redirect URI you'll ever use (prod + local dev) in one call -
Swiggy's docs say new URIs after registration need an email to
builders@swiggy.in, so it's cheaper to register all of them now.
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from wi_common.swiggy.oauth import register_client  # noqa: E402


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--redirect-uri", action="append", required=True, dest="redirect_uris")
    parser.add_argument("--client-name", default="Wi")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if args.dry_run:
        print(json.dumps({
            "client_name": args.client_name,
            "redirect_uris": args.redirect_uris,
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
        }, indent=2))
        return

    response = await register_client(args.redirect_uris, args.client_name)
    print(json.dumps(response, indent=2))
    client_id = response.get("client_id")
    if client_id:
        print(f"\nSet SWIGGY_CLIENT_ID={client_id} on wi-web-service.")


if __name__ == "__main__":
    asyncio.run(main())
