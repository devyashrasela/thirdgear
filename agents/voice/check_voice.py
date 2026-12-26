"""Read-only Cartesia check: `uv run python -m voice.check_voice`.

Lists feminine Hindi voices and says whether CARTESIA_VOICE_ID is usable.
The API key is sent only to Cartesia and is never printed.
"""

import ssl
import sys

import httpx
import truststore

from shared.settings import AgentSettings

_API = "https://api.cartesia.ai"
_VERSION = "2026-08-14"


def main() -> None:
    cfg = AgentSettings()
    key = cfg.cartesia_api_key.get_secret_value()
    if not key:
        sys.exit("Set CARTESIA_API_KEY in agents/.env first.")
    sys.stdout.reconfigure(encoding="utf-8")

    with httpx.Client(
        base_url=_API,
        headers={"Authorization": f"Bearer {key}", "Cartesia-Version": _VERSION},
        verify=truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT),
        timeout=20,
    ) as http:
        listed = http.get("/voices", params={"language": "hi", "gender": "feminine", "limit": 100})
        if not listed.is_success:
            sys.exit(f"Cartesia refused the voice list: status {listed.status_code}.")
        for voice in listed.json()["data"]:
            print(f"{voice['id']}  {voice['name']}: {voice.get('description', '')[:90]}")

        chosen = http.get(f"/voices/{cfg.cartesia_voice_id}")
        if not chosen.is_success:
            sys.exit(f"\nCARTESIA_VOICE_ID is NOT usable: status {chosen.status_code}.")
        found = chosen.json()
        print(f"\nConfigured: {found['name']} (gender: {found.get('gender', 'unknown')})")


if __name__ == "__main__":
    main()
