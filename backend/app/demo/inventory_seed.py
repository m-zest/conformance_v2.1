"""Demo entries for the AI inventory.

Covers the tools in the demo (so their live usage appears next to the use case), a few
requests at different review stages, and one tool, Contract Review, that is in use but
deliberately not registered, so the dashboard shows it as unapproved AI use.
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select

from ..api.inventory import teams
from ..db import SessionLocal, utcnow
from ..models import Application, UseCase, UseCaseComment, UseCaseReview

# Review outcomes are listed in team order (by default Security, Privacy, Legal, Architecture).
USE_CASES = [
    {"name": "Internal Assistant for all employees", "app": "internal-assistant", "days": 60, "stage": "production",
     "risk_class": "limited", "ai_system": "GPT-4o mini through the AI gateway", "vendor": "OpenAI",
     "owner_name": "Giulia Ferrari", "department": "Digital Workplace", "audience": "internal",
     "expected_users": "All employees",
     "purpose": "General writing, summarising and translation help for everyday work.",
     "data_categories": ["personal", "confidential"],
     "pii_details": "Names and email addresses in pasted text. Card numbers, IBANs and national IDs are masked by "
                    "the gateway before they reach the provider.",
     "human_oversight": "A person always reviews the output before it is used.",
     "reviews": [("approved", "Approved on condition that all traffic goes through the gateway with the Standard policy."),
                 ("approved", "Data protection impact assessment completed, reference DPIA-2026-014."),
                 ("approved", "Provider terms reviewed: no training on company data, EU data processing addendum signed."),
                 ("approved", "Fits the reference architecture. Owner: Digital Workplace.")]},
    {"name": "Customer support reply drafting", "app": "support-desk", "days": 45, "stage": "production",
     "risk_class": "limited", "ai_system": "GPT-4o mini through the AI gateway", "vendor": "OpenAI",
     "owner_name": "Luca Moretti", "department": "Customer Support", "audience": "customers",
     "expected_users": "5 support agents",
     "purpose": "Drafts replies to customer tickets. An agent edits and sends every reply.",
     "data_categories": ["personal", "customer", "financial"],
     "pii_details": "Customer names, email addresses, phone numbers, order details and sometimes card numbers.",
     "human_oversight": "A person always reviews the output before it is used.",
     "reviews": [("approved", "Strict policy required: contact details and card numbers are masked."),
                 ("approved", "Customers are informed in the privacy notice that AI assists the support team."),
                 ("approved", ""), ("approved", "")]},
    {"name": "Coding assistants (Claude Code, Codex)", "app": "developer-tools", "days": 20, "stage": "pilot",
     "risk_class": "minimal", "ai_system": "Claude Sonnet and GPT-4.1 through the AI gateway",
     "vendor": "Anthropic, OpenAI", "owner_name": "Oliver Brandt", "department": "Engineering",
     "audience": "internal", "expected_users": "12 developers",
     "purpose": "Code generation, refactoring and debugging in the terminal.",
     "data_categories": ["source_code", "confidential"], "pii_details": "",
     "human_oversight": "A person always reviews the output before it is used.",
     "reviews": [("approved", "Credentials must stay blocked. Pilot limited to the Engineering team."),
                 ("not_applicable", "No personal data in scope."),
                 ("approved", "Licence terms allow use of generated code."),
                 ("changes_requested", "The pilot runs in monitor mode. Switch the policy to enforce before "
                                       "moving to production.")]},
    {"name": "Microsoft 365 Copilot", "app": "m365-copilot", "days": 90, "stage": "production",
     "risk_class": "limited", "ai_system": "Microsoft 365 Copilot", "vendor": "Microsoft",
     "owner_name": "Pieter de Vries", "department": "IT", "audience": "internal", "expected_users": "24 licences",
     "purpose": "Copilot in Word, Excel, Outlook, Teams and Copilot Chat for licensed users.",
     "data_categories": ["personal", "employee", "customer", "confidential"],
     "pii_details": "Any content in the user's mailbox, files and chats that Copilot can access.",
     "human_oversight": "A person always reviews the output before it is used.",
     "reviews": [("approved", "Purview data loss prevention for Copilot enabled. Monitored through the connector."),
                 ("approved", "Covered by the Microsoft 365 data processing agreement."),
                 ("approved", ""), ("approved", "")]},
    {"name": "GitHub Copilot", "app": "github-copilot", "days": 120, "stage": "production", "risk_class": "minimal",
     "ai_system": "GitHub Copilot Business", "vendor": "GitHub", "owner_name": "Oliver Brandt",
     "department": "Engineering", "audience": "internal", "expected_users": "12 seats",
     "purpose": "Code completion and chat in the editor.", "data_categories": ["source_code"], "pii_details": "",
     "human_oversight": "A person always reviews the output before it is used.",
     "reviews": [("approved", "Content exclusion configured for the payments and infrastructure repositories."),
                 ("not_applicable", ""), ("approved", ""), ("approved", "")]},
    {"name": "CV screening assistant", "app": None, "days": 6, "stage": "proposed", "risk_class": "high",
     "ai_system": "Not decided", "vendor": "", "owner_name": "Emma Fischer", "department": "Human Resources",
     "audience": "internal", "expected_users": "3 recruiters", "automated_decisions": True, "source": "request_form",
     "purpose": "Rank incoming CVs against the job description so recruiters see the strongest candidates first.",
     "data_categories": ["personal", "special"],
     "pii_details": "Candidate names, contact details, work history, education, and possibly age, nationality "
                    "or health information included in CVs.",
     "human_oversight": "A person reviews the output some of the time.",
     "reviews": [("approved", "No objection from a security point of view if hosted in the EU."),
                 ("rejected", "Ranking candidates is a high-risk use under the EU AI Act (employment). It needs a "
                              "full impact assessment and works council agreement before it can be reconsidered."),
                 ("changes_requested", "Define how a recruiter reviews every ranking and how candidates are informed."),
                 ("pending", "")]},
    {"name": "Invoice data extraction", "app": None, "days": 9, "stage": "pilot", "risk_class": "minimal",
     "ai_system": "Document extraction model", "vendor": "Microsoft Azure", "owner_name": "Tomasz Nowak",
     "department": "Finance", "audience": "internal", "expected_users": "4 accounts payable staff",
     "purpose": "Read supplier invoices and pre-fill the accounts payable system.",
     "data_categories": ["financial"], "pii_details": "Supplier bank details (IBAN) and contact names on invoices.",
     "human_oversight": "A person always reviews the output before it is used.",
     "reviews": [("approved", ""), ("approved", "Supplier contact data only, covered by the existing processing record."),
                 ("pending", ""), ("pending", "")]},
    {"name": "Sales call summaries", "app": None, "days": 1, "stage": "proposed", "risk_class": "unassessed",
     "ai_system": "Meeting transcription with summaries", "vendor": "Not decided", "owner_name": "James Whitfield",
     "department": "Sales", "audience": "internal", "expected_users": "About 20 sales staff",
     "source": "request_form",
     "purpose": "Summarise recorded customer calls and add the next steps to the CRM automatically.",
     "data_categories": ["personal", "customer"],
     "pii_details": "Customer names, phone numbers and anything said on the call.",
     "human_oversight": "A person reviews the output some of the time.",
     "reviews": [("pending", ""), ("pending", ""), ("pending", ""), ("pending", "")]},
    {"name": "Marketing image generation", "app": None, "days": 0.15, "stage": "proposed",
     "risk_class": "unassessed", "ai_system": "Image generation", "vendor": "Not decided",
     "owner_name": "Ines Carvalho", "department": "Marketing", "audience": "public", "expected_users": "3",
     "source": "request_form",
     "purpose": "Create illustrations for social media posts and the website.", "data_categories": ["public"],
     "pii_details": "", "human_oversight": "A person always reviews the output before it is used.",
     "reviews": [("pending", ""), ("pending", ""), ("pending", ""), ("pending", "")]},
]


async def seed_inventory() -> int:
    return await seed_use_cases(USE_CASES, "meridian.example")


async def seed_use_cases(specs: list[dict], domain: str) -> int:
    """Create the given use cases with their review history, once, in an empty inventory."""
    async with SessionLocal() as session:
        if (await session.execute(select(func.count(UseCase.id)))).scalar_one() > 0:
            return 0
        apps = {a.slug: a.id for a in (await session.execute(select(Application))).scalars()}
        team_list = teams()
        now = utcnow()
        for number, spec in enumerate(specs, start=1):
            created = now - timedelta(days=spec["days"])
            first = spec["owner_name"].split()[0].lower()
            last = "".join(spec["owner_name"].split()[1:]).lower()
            owner_email = f"{first}.{last}@{domain}"
            source = spec.get("source", "dashboard")
            author = f"{owner_email} (request form)" if source == "request_form" else f"ai-governance@{domain}"
            u = UseCase(
                ref=f"AI-{number:04d}", name=spec["name"], purpose=spec["purpose"], owner_name=spec["owner_name"],
                owner_email=owner_email, department=spec["department"], stage=spec["stage"],
                risk_class=spec["risk_class"], ai_system=spec["ai_system"], vendor=spec["vendor"],
                app_id=apps.get(spec["app"]) if spec["app"] else None, audience=spec["audience"],
                data_categories=spec["data_categories"], pii_details=spec["pii_details"],
                automated_decisions=spec.get("automated_decisions", False), expected_users=spec["expected_users"],
                human_oversight=spec["human_oversight"], source=source, created_at=created, created_by=author,
                updated_at=created, updated_by=author)
            session.add(u)
            await session.flush()
            how = "Submitted through the request form" if source == "request_form" else "Registered the use case"
            session.add(UseCaseComment(use_case_id=u.id, ts=created, author=author, kind="change",
                                       text=f"{how} and requested review from {', '.join(team_list)}."))
            for index, team in enumerate(team_list):
                status, note = spec["reviews"][index] if index < len(spec["reviews"]) else ("pending", "")
                decided = created + timedelta(hours=6 + 20 * index) if status != "pending" else None
                if decided and decided > now:
                    decided = now - timedelta(minutes=5 * (len(team_list) - index))
                reviewer = f"{team.lower().replace(' ', '.')}@{domain}" if decided else None
                shared = bool(note) and status in ("changes_requested", "rejected")
                session.add(UseCaseReview(use_case_id=u.id, team=team, status=status, note=note, reviewer=reviewer,
                                          decided_at=decided, note_shared=shared))
                if decided:
                    label = {"approved": "Approved", "rejected": "Rejected", "changes_requested": "Changes requested",
                             "not_applicable": "Not applicable"}[status]
                    session.add(UseCaseComment(use_case_id=u.id, ts=decided, author=reviewer, team=team,
                                               kind="decision", text=f"{team}: {label}." + (f" {note}" if note else ""),
                                               shared=shared))
                    u.updated_at, u.updated_by = max(u.updated_at, decided), reviewer
        await session.commit()
        return len(specs)
