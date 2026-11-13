"""Submit the Wi Expert carousel templates (wi_expert_2_v1, wi_expert_3_v1)
to Meta for approval.

Uses the expert picture the website serves as each card's sample image
(Meta needs one at creation; real sends pass each expert's own picture).
The template structure lives in wi_super_root/agent/channel/expert_template.py.

Run where META_WHATSAPP_ACCESS_TOKEN is set (e.g. inside wi-super-root):
  python scripts/create_wi_expert_templates.py --waba-id <ID> --app-id <ID> [--dry-run]

The WhatsApp Business Account ID is in WhatsApp Manager (Account tools ->
Phone numbers, or the URL's waba_id). Already-existing names are reported,
not overwritten.
"""
import argparse
import json
import os
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from wi_super_root.agent.channel import expert_template  # noqa: E402

GRAPH = "https://graph.facebook.com/v24.0"
DEFAULT_IMAGE = ROOT / "wi_web_service" / "static" / "experts" / "priya-raman.png"


def upload_sample_image(app_id: str, token: str, image: Path) -> str:
    """Meta's Resumable Upload API: returns the header_handle for the image."""
    data = image.read_bytes()
    session = httpx.post(
        f"{GRAPH}/{app_id}/uploads",
        params={"file_name": image.name, "file_length": len(data), "file_type": "image/png", "access_token": token},
        timeout=30,
    ).json()
    if "id" not in session:
        raise SystemExit(f"upload session failed: {session}")
    uploaded = httpx.post(
        f"{GRAPH}/{session['id']}",
        headers={"Authorization": f"OAuth {token}", "file_offset": "0"},
        content=data,
        timeout=60,
    ).json()
    if "h" not in uploaded:
        raise SystemExit(f"upload failed: {uploaded}")
    return uploaded["h"]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--waba-id", required=True)
    parser.add_argument("--app-id", required=True)
    parser.add_argument("--image", type=Path, default=DEFAULT_IMAGE)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if args.dry_run:
        for count in sorted(expert_template.TEMPLATE_NAMES):
            print(json.dumps(expert_template.definition(count, "<header_handle>"), indent=2))
        return

    token = os.environ["META_WHATSAPP_ACCESS_TOKEN"]
    handle = upload_sample_image(args.app_id, token, args.image)
    for count in sorted(expert_template.TEMPLATE_NAMES):
        body = expert_template.definition(count, handle)
        response = httpx.post(
            f"{GRAPH}/{args.waba_id}/message_templates",
            headers={"Authorization": f"Bearer {token}"},
            json=body,
            timeout=30,
        ).json()
        print(body["name"], "->", json.dumps(response))


if __name__ == "__main__":
    main()
