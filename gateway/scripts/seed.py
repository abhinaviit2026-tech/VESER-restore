"""
Seed helper — provisions a demo user (with a chosen plan) and prints a fresh
VESPER API key you can use immediately against the running gateway.

Usage:
    python -m scripts.seed --email demo@vesper.ai --plan pro
The API key is shown ONCE (only its hash is stored).
"""
from __future__ import annotations

import argparse
import asyncio
import secrets

from app.db.models.enums import PlanTier, SubscriptionStatus
from app.db.models.subscription import Subscription
from app.db.session import SessionLocal
from app.repositories.api_keys import ApiKeyRepository
from app.repositories.users import UserRepository
from app.services.key_service import KeyService


async def seed(email: str, password: str, plan: PlanTier, admin: bool) -> None:
    async with SessionLocal() as session:
        users = UserRepository(session)
        keys = KeyService(ApiKeyRepository(session), users)

        user = await users.get_by_email(email)
        if user is None:
            from app.core.security import hash_password
            user = await users.create(
                email=email, password_hash=hash_password(password), is_admin=admin)
            user.subscription = Subscription(
                plan=plan, status=SubscriptionStatus.active, credits=10)
            await session.flush()
            created = True
        else:
            created = False
            if user.subscription:
                user.subscription.plan = plan

        issued = await keys.create(user.id, name="seed-key")
        await session.commit()

        print("\n" + "=" * 60)
        print(f"  User:    {email}  ({'created' if created else 'existing'})")
        print(f"  Plan:    {plan.value}")
        print(f"  Admin:   {admin}")
        print(f"  API key: {issued.plaintext}")
        print("=" * 60)
        print("  Store this key now — it will not be shown again.\n")


def main() -> None:
    p = argparse.ArgumentParser(description="Seed a VESPER gateway user + API key")
    p.add_argument("--email", default="demo@vesper.ai")
    p.add_argument("--password", default=secrets.token_urlsafe(12))
    p.add_argument("--plan", default="pro", choices=[t.value for t in PlanTier])
    p.add_argument("--admin", action="store_true")
    args = p.parse_args()
    asyncio.run(seed(args.email, args.password, PlanTier(args.plan), args.admin))


if __name__ == "__main__":
    main()
