import httpx

from conftest import settle

TEAMS = ["Security", "Privacy", "Legal", "Architecture"]


def public_client(admin):
    return httpx.AsyncClient(transport=admin._transport, base_url="http://gateway")


async def test_demo_inventory_is_seeded(admin):
    data = (await admin.get("/api/inventory")).json()
    assert data["teams"] == TEAMS
    assert data["summary"]["total"] >= 9
    by_name = {i["name"]: i for i in data["items"]}
    assert by_name["Internal Assistant for all employees"]["decision"] == "approved"
    assert by_name["CV screening assistant"]["decision"] == "rejected"
    assert by_name["Coding assistants (Claude Code, Codex)"]["decision"] == "changes_requested"
    assert by_name["Sales call summaries"]["decision"] == "awaiting_review"
    assert by_name["Invoice data extraction"]["decision"] == "in_review"
    assert [r["team"] for r in by_name["Sales call summaries"]["reviews"]] == TEAMS


async def test_register_review_and_approve(admin):
    created = await admin.post("/api/inventory", json={
        "name": "Contract clause comparison", "purpose": "Compare supplier contracts against our standard terms.",
        "owner_name": "Francesca Greco", "owner_email": "francesca.greco@meridian.example", "department": "Legal",
        "stage": "pilot", "data_categories": ["confidential"], "ai_system": "Claude through the gateway"})
    assert created.status_code == 200, created.text
    uc = created.json()
    assert uc["ref"].startswith("AI-") and uc["decision"] == "awaiting_review" and uc["source"] == "dashboard"
    assert [r["status"] for r in uc["reviews"]] == ["pending"] * 4
    assert "requested review from Security, Privacy, Legal, Architecture" in uc["comments"][0]["text"]

    url = f"/api/inventory/{uc['id']}/reviews"
    assert (await admin.post(f"{url}/Privacy", json={"status": "changes_requested"})).status_code == 400
    step = (await admin.post(f"{url}/Privacy", json={"status": "changes_requested",
                                                     "note": "Add the retention period."})).json()
    assert step["decision"] == "changes_requested"
    await admin.post(f"{url}/Security", json={"status": "approved"})
    assert (await admin.post(f"{url}/Privacy", json={"status": "approved"})).json()["decision"] == "in_review"
    await admin.post(f"{url}/Legal", json={"status": "approved", "note": "Fine."})
    final = (await admin.post(f"{url}/Architecture", json={"status": "not_applicable"})).json()
    assert final["decision"] == "approved"
    assert sum(1 for c in final["comments"] if c["kind"] == "decision") == 5
    assert (await admin.post(f"{url}/Unknown", json={"status": "approved"})).status_code == 404

    patched = (await admin.patch(f"/api/inventory/{uc['id']}", json={"stage": "production", "risk_class": "limited"})).json()
    assert patched["stage"] == "production"
    assert "stage from Pilot to Production" in patched["comments"][-1]["text"]
    assert (await admin.patch(f"/api/inventory/{uc['id']}", json={"stage": "nonsense"})).status_code == 400

    commented = (await admin.post(f"/api/inventory/{uc['id']}/comments", json={"text": "Rollout on 1 December.",
                                                                              "team": "Legal"})).json()
    assert commented["comments"][-1]["text"] == "Rollout on 1 December." and commented["comments"][-1]["team"] == "Legal"
    log = (await admin.get("/api/audit/admin-log")).json()
    assert {"inventory.created", "inventory.review", "inventory.updated"} <= {e["action"] for e in log}


async def test_unapproved_tool_use_is_reported_until_approved(admin):
    tool = (await admin.post("/api/apps", json={"name": "Translation Helper", "slug": "translation-helper"})).json()
    key = (await admin.post(f"/api/apps/{tool['id']}/keys", json={"name": "test"})).json()["key"]
    resp = await admin.post("/v1/chat/completions", headers={"Authorization": f"Bearer {key}",
                                                             "X-End-User": "hannah.vogel@meridian.example"},
                            json={"model": "m", "messages": [{"role": "user", "content": "Translate: good morning"}]})
    assert resp.status_code == 200
    await settle()
    flagged = {t["app"]["name"] for t in (await admin.get("/api/inventory")).json()["unapproved_tools"]}
    assert "Translation Helper" in flagged

    uc = (await admin.post("/api/inventory", json={"name": "Translation of internal documents", "app_id": tool["id"],
                                                   "purpose": "Translate memos."})).json()
    assert uc["usage"]["interactions"] >= 1 and uc["usage"]["users"] >= 1
    for team in TEAMS:
        await admin.post(f"/api/inventory/{uc['id']}/reviews/{team}", json={"status": "approved"})
    flagged = {t["app"]["name"] for t in (await admin.get("/api/inventory")).json()["unapproved_tools"]}
    assert "Translation Helper" not in flagged
    assert (await admin.post("/api/inventory", json={"name": "Bad link", "app_id": "missing"})).status_code == 400


async def test_request_form_creates_a_use_case(admin):
    public = public_client(admin)
    config = (await public.get("/api/intake/config")).json()
    assert config["teams"] == TEAMS and "special" in config["data_categories"]
    form = {"requester_name": "Noah Becker", "requester_email": "Noah.Becker@meridian.example",
            "department": "Marketing", "name": "Newsletter personalisation",
            "purpose": "Write personalised newsletter intros per customer segment.", "ai_system": "ChatGPT",
            "vendor": "OpenAI", "usage": "trying", "audience": "customers", "expected_users": "3",
            "data_categories": ["personal", "customer"], "pii_details": "First names and purchase history.",
            "automated_decisions": False, "oversight": "always", "notes": "Budget already approved."}
    missing_pii = await public.post("/api/intake", json={**form, "pii_details": ""})
    assert missing_pii.status_code == 400 and "personal" in missing_pii.json()["detail"]
    assert (await public.post("/api/intake", json={**form, "website": "spam"})).status_code == 400
    assert (await public.post("/api/intake", json={**form, "requester_email": "not-an-email"})).status_code == 400
    submitted = await public.post("/api/intake", json=form)
    assert submitted.status_code == 200, submitted.text
    ref = submitted.json()["ref"]

    items = (await admin.get("/api/inventory", params={"q": ref})).json()["items"]
    assert len(items) == 1
    uc = (await admin.get(f"/api/inventory/{items[0]['id']}")).json()
    assert uc["source"] == "request_form" and uc["stage"] == "pilot" and uc["owner_email"] == "noah.becker@meridian.example"
    assert uc["audience"] == "customers" and uc["pii_details"] == "First names and purchase history."
    assert any("Budget already approved." in c["text"] for c in uc["comments"])

    assert (await public.get("/api/intake/status", params={"ref": ref, "email": "someone@else.example"})).status_code == 404
    status = (await public.get("/api/intake/status", params={"ref": ref.lower(), "email": "noah.becker@meridian.example"})).json()
    assert status["decision"] == "awaiting_review" and len(status["reviews"]) == 4

    await admin.post(f"/api/inventory/{uc['id']}/reviews/Privacy", json={
        "status": "changes_requested", "note": "Use customer segments, not individual purchase history."})
    await admin.post(f"/api/inventory/{uc['id']}/reviews/Security", json={"status": "approved", "note": "internal remark"})
    status = (await public.get("/api/intake/status", params={"ref": ref, "email": "noah.becker@meridian.example"})).json()
    notes = {r["team"]: r["note"] for r in status["reviews"]}
    assert status["decision"] == "changes_requested"
    assert notes["Privacy"].startswith("Use customer segments") and notes["Security"] == ""
    assert (await public.get("/api/inventory")).status_code == 401   # the inventory itself needs a login
    await public.aclose()


async def test_inventory_export(admin):
    export = await admin.get("/api/inventory/export")
    assert export.status_code == 200
    header = export.text.splitlines()[0]
    assert "security_review" in header and "architecture_review" in header and "personal_data_details" in header
    assert "CV screening assistant" in export.text


async def _submit(public, name="Meeting minutes assistant", email="lea.fontaine@meridian.example"):
    form = {"requester_name": "Lea Fontaine", "requester_email": email, "department": "Operations", "name": name,
            "purpose": "Draft minutes from meeting transcripts for the operations team.", "usage": "idea",
            "audience": "internal", "data_categories": ["employee"], "pii_details": "Names of attendees.",
            "oversight": "always"}
    resp = await public.post("/api/intake", json=form)
    assert resp.status_code == 200, resp.text
    return resp.json()


async def test_review_portal_reviewer_decides_without_an_account(admin):
    public = public_client(admin)
    submitted = await _submit(public)
    uc_id = (await admin.get("/api/inventory", params={"q": submitted["ref"]})).json()["items"][0]["id"]

    assert (await admin.post("/api/reviewers", json={"name": "Sara Lindqvist", "email": "sara@meridian.example",
                                                     "team": "Unknown"})).status_code == 400
    created = await admin.post("/api/reviewers", json={"name": "Sara Lindqvist", "email": "Sara@meridian.example",
                                                       "team": "Privacy"})
    assert created.status_code == 200, created.text
    reviewer = created.json()
    assert reviewer["email"] == "sara@meridian.example" and "/review#r." in reviewer["link"]
    token = reviewer["link"].split("#", 1)[1]
    auth = {"Authorization": f"Bearer {token}"}

    assert (await public.get("/api/review/me")).status_code == 401
    assert (await public.get("/api/review/me", headers={"Authorization": "Bearer r.x.y"})).status_code == 401
    assert (await public.get("/api/review/me", headers={"Authorization": f"Bearer {token[:-2]}aa"})).status_code == 401
    me = (await public.get("/api/review/me", headers=auth)).json()
    assert me["team"] == "Privacy" and me["teams"] == TEAMS

    cases = (await public.get("/api/review/cases", headers=auth)).json()
    waiting = [c for c in cases["items"] if c["my_status"] == "pending"]
    assert any(c["id"] == uc_id for c in waiting) and cases["counts"]["waiting"] >= 1
    detail = (await public.get(f"/api/review/cases/{uc_id}", headers=auth)).json()
    assert detail["purpose"].startswith("Draft minutes") and detail["data_categories"] == ["Employee data"]
    assert [r["team"] for r in detail["reviews"]] == TEAMS

    bad = await public.post(f"/api/review/cases/{uc_id}/decision", headers=auth, json={"status": "rejected"})
    assert bad.status_code == 400
    decided = (await public.post(f"/api/review/cases/{uc_id}/decision", headers=auth, json={
        "status": "changes_requested", "note": "Delete transcripts after 30 days.", "share_note": True})).json()
    assert decided["decision"] == "changes_requested" and decided["my_status"] == "changes_requested"
    await public.post(f"/api/review/cases/{uc_id}/comments", headers=auth,
                      json={"text": "Checked with the works council.", "share": False})

    # The console sees the decision at once, made by the reviewer through the portal.
    uc = (await admin.get(f"/api/inventory/{uc_id}")).json()
    privacy = next(r for r in uc["reviews"] if r["team"] == "Privacy")
    assert privacy["status"] == "changes_requested" and privacy["reviewer"] == "sara@meridian.example"
    assert privacy["note_shared"] is True
    assert uc["comments"][-1]["text"] == "Checked with the works council." and uc["comments"][-1]["shared"] is False
    log = (await admin.get("/api/audit/admin-log")).json()
    assert any(e["action"] == "inventory.review" and "review portal" in e["actor"] for e in log)

    renewed = (await admin.post(f"/api/reviewers/{reviewer['id']}/new-link")).json()
    assert renewed["link"] != reviewer["link"]
    assert (await public.get("/api/review/me", headers=auth)).status_code == 401
    new_auth = {"Authorization": "Bearer " + renewed["link"].split("#", 1)[1]}
    assert (await public.get("/api/review/me", headers=new_auth)).status_code == 200
    revoked = (await admin.delete(f"/api/reviewers/{reviewer['id']}")).json()
    assert revoked["revoked"] is True and revoked["link"] is None
    assert (await public.get("/api/review/me", headers=new_auth)).status_code == 401
    await public.aclose()


async def test_requester_link_shows_status_shared_notes_and_takes_replies(admin):
    public = public_client(admin)
    submitted = await _submit(public, name="Expense receipt reader", email="tom.weber@meridian.example")
    assert "/request/track#q." in submitted["link"]
    token = submitted["link"].split("#", 1)[1]
    auth = {"Authorization": f"Bearer {token}"}
    uc_id = (await admin.get("/api/inventory", params={"q": submitted["ref"]})).json()["items"][0]["id"]

    assert (await public.get("/api/intake/track")).status_code == 401
    assert (await public.get("/api/intake/track", headers={"Authorization": f"Bearer q.{uc_id}.forged"})).status_code == 401
    view = (await public.get("/api/intake/track", headers=auth)).json()
    assert view["ref"] == submitted["ref"] and view["decision"] == "awaiting_review"
    assert view["details"]["purpose"].startswith("Draft minutes") and len(view["reviews"]) == 4

    url = f"/api/inventory/{uc_id}"
    await admin.post(f"{url}/reviews/Security", json={"status": "approved", "note": "Internal: vendor checked."})
    await admin.post(f"{url}/reviews/Legal", json={"status": "approved", "note": "Keep receipts in the EU.",
                                                   "share_note": True})
    await admin.post(f"{url}/reviews/Privacy", json={"status": "changes_requested", "note": "Blur card numbers."})
    await admin.post(f"{url}/comments", json={"text": "Internal discussion only."})
    await admin.post(f"{url}/comments", json={"text": "We aim to decide by Friday.", "share": True})

    view = (await public.get("/api/intake/track", headers=auth)).json()
    notes = {r["team"]: r["note"] for r in view["reviews"]}
    assert notes == {"Security": "", "Privacy": "Blur card numbers.", "Legal": "Keep receipts in the EU.",
                     "Architecture": ""}
    texts = [u["text"] for u in view["updates"]]
    assert "Approved." in texts and not any("vendor checked" in t for t in texts)
    assert "We aim to decide by Friday." in texts and "Internal discussion only." not in texts

    assert (await public.post("/api/intake/track/reply", headers=auth, json={"text": "x"})).status_code == 422
    replied = (await public.post("/api/intake/track/reply", headers=auth,
                                 json={"text": "Card numbers are now blurred before upload."})).json()
    assert replied["updates"][-1] == {**replied["updates"][-1], "kind": "requester", "who": "You"}
    uc = (await admin.get(url)).json()
    assert uc["comments"][-1]["kind"] == "requester" and uc["comments"][-1]["shared"] is True

    link = (await admin.get(f"{url}/requester-link")).json()
    assert link["link"] == submitted["link"] and link["email"] == "tom.weber@meridian.example"
    await public.aclose()


def test_starter_data_is_valid():
    """demo/starter.json, loaded by a live installation, must be consistent before anyone edits it."""
    from demo import synth
    from app.api.inventory import AUDIENCES, DATA_CATEGORIES, REVIEW_STATUSES, RISK_CLASSES, STAGES

    data = synth.load_starter("acme.example")
    assert len(data["users"]) == 4 and len(data["use_cases"]) == 10
    assert all(u["email"].endswith("@acme.example") and u["team"] for u in data["users"])
    tools = {t["slug"] for t in data["tools"]}
    assert "internal-assistant" in tools
    for uc in data["use_cases"]:
        assert uc["stage"] in STAGES and uc["risk_class"] in RISK_CLASSES and uc["audience"] in AUDIENCES
        assert all(c in DATA_CATEGORIES for c in uc["data_categories"])
        assert uc["app"] is None or uc["app"] in tools
        assert len(uc["reviews"]) == 4
        for status, note in uc["reviews"]:
            assert status in REVIEW_STATUSES
            assert note or status not in ("changes_requested", "rejected")
