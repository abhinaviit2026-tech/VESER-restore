"""
Idempotent bootstrap helper used by run.sh / run.bat.

Guarantees the gateway has a usable VESPER API key without the user running any
manual seeding. The plaintext key lives in `API_KEY.txt` (git-ignored) as the
single source of truth:

  • API_KEY.txt missing  → provision a demo user (if needed) + a fresh key,
                            write the plaintext to API_KEY.txt, print it.
  • API_KEY.txt present  → do nothing (key already provisioned).

Run AFTER `alembic upgrade head`.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

from app.core.config import settings
from app.core.security import hash_password
from app.db.models.enums import PlanTier, SubscriptionStatus
from app.db.models.subscription import Subscription
from app.db.session import SessionLocal
from app.repositories.api_keys import ApiKeyRepository
from app.repositories.users import UserRepository
from app.services.key_service import KeyService

KEY_FILE = Path(settings.routing_config_path).parents[2] / "API_KEY.txt"  # gateway/
DEMO_EMAIL = "demo@vesper.ai"
DEMO_PASSWORD = "vesper-demo-password"


async def ensure() -> None:
    if KEY_FILE.exists() and KEY_FILE.read_text(encoding="utf-8").strip():
        print(f"[ensure_key] API key already provisioned → {KEY_FILE}")
        return

    async with SessionLocal() as session:
        users = UserRepository(session)
        keys = KeyService(ApiKeyRepository(session), users)

        user = await users.get_by_email(DEMO_EMAIL)
        if user is None:
            user = await users.create(
                email=DEMO_EMAIL, password_hash=hash_password(DEMO_PASSWORD),
                is_admin=True)
            user.subscription = Subscription(
                plan=PlanTier.pro, status=SubscriptionStatus.active, credits=10)
            await session.flush()

        issued = await keys.create(user.id, name="bootstrap")
        await session.commit()

    KEY_FILE.write_text(issued.plaintext + "\n", encoding="utf-8")
    print("\n" + "=" * 60)
    print("  VESPER gateway is provisioned.")
    print(f"  User:    {DEMO_EMAIL}  (plan: pro, admin)")
    print(f"  API key: {issued.plaintext}")
    print(f"  Saved to: {KEY_FILE}")
    print("=" * 60 + "\n")


if __name__ == "__main__":
    asyncio.run(ensure())
