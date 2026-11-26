"""Starter data for a live installation (STARTER_DATA=true).

Loaded once into an empty database from demo/starter.json: the people who use the sample chatbot,
the chatbot as a registered tool with its key (DEMO_APP_KEY), and the AI inventory. There is no
synthetic activity: every interaction, finding, alert and trace comes from real use.
"""
from __future__ import annotations

import logging

from sqlalchemy import select

from demo import synth

from ..config import settings
from ..db import SessionLocal
from ..models import ApiKey, Application, Policy, User
from ..security import hash_key
from .inventory_seed import seed_use_cases

log = logging.getLogger("conformance.starter")


async def load() -> None:
    data = synth.load_starter(settings.company_domain)
    async with SessionLocal() as session:
        policies = {p.name: p.id for p in (await session.execute(select(Policy))).scalars()}
        existing = {a.slug: a for a in (await session.execute(select(Application))).scalars()}
        for tool in data["tools"]:
            if tool["slug"] not in existing:
                app = Application(slug=tool["slug"], name=tool["name"], kind="gateway", vendor="Internal",
                                  description=tool["description"], owner=tool["owner"],
                                  policy_id=policies.get(tool["policy"]), trust_end_user=True)
                session.add(app)
                existing[tool["slug"]] = app
                log.info("registered tool %s", tool["name"])
        await session.flush()

        chatbot = existing.get("internal-assistant")
        if chatbot is not None and settings.demo_app_key:
            digest = hash_key(settings.demo_app_key)
            if (await session.execute(select(ApiKey).where(ApiKey.key_hash == digest))).first() is None:
                session.add(ApiKey(app_id=chatbot.id, name="Sample chatbot (DEMO_APP_KEY)",
                                   prefix=settings.demo_app_key[:10], key_hash=digest, created_by="system"))
                log.info("registered the sample chatbot key")
        elif chatbot is not None:
            log.warning("DEMO_APP_KEY is empty: the sample chatbot cannot call the gateway")

        known = set((await session.execute(select(User.external_id))).scalars())
        for person in data["users"]:
            if person["email"] not in known:
                session.add(User(external_id=person["email"], email=person["email"], display_name=person["name"],
                                 team=person["team"], title=person["title"], source="directory"))
        await session.commit()

    created = await seed_use_cases(data["use_cases"], data["domain"])
    if created:
        log.info("loaded %d use cases into the AI inventory", created)
