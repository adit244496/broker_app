"""Sales managers and HODs in the portal: limited to their projects, what each may do, and uploading content."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.db import SessionLocal
from app.models import AdminUser, ProjectHod, ProjectSalesManager, ReviewLink
from app.project_media import media_dir
from app.sales_managers import merge_contacts
from conftest import ABC_EMAIL, ADMIN_EMAIL, admin_token, bearer, broker_token

MINE, OTHER = "a0P002", "a0P001"
PDF = b"%PDF-1.7 test"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20
MP4 = b"\x00\x00\x00\x18ftypmp42" + b"0" * 20


def add_manager(client, admin, name="Rina", projects=(MINE,), role="sales_manager"):
    body = {"name": name, "email": f"{name.lower()}@ambujaneotia.com", "password": "a-long-password", "role": role}
    manager = client.post("/admin/settings/sales-managers", json=body, headers=admin).json()
    res = client.put(f"/admin/settings/sales-managers/{manager['id']}/projects", json={"projectIds": list(projects)}, headers=admin)
    assert res.status_code == 200, res.text
    login = client.post("/admin/auth/login", json={"email": body["email"], "password": body["password"]}).json()
    return manager["id"], bearer(login["token"])


def upload(client, headers, project=MINE, kind="document", file=("Price list.pdf", PDF), **data):
    return client.post(f"/admin/projects/{project}/content", data={"kind": kind, **data}, files={"file": file} if file else None, headers=headers)


def test_one_manager_several_projects_and_one_project_several_managers(client):
    admin = bearer(admin_token(client))
    rina, _ = add_manager(client, admin, "Rina", (MINE, OTHER))
    arun, _ = add_manager(client, admin, "Arun", (MINE,))
    rows = {m["name"]: m["projectIds"] for m in client.get("/admin/settings/sales-managers", headers=admin).json()["records"]}
    assert rows == {"Rina": sorted([MINE, OTHER]), "Arun": [MINE]}
    projects = {p["Id"]: [m["name"] for m in p["salesManagers"]] for p in client.get("/admin/projects", headers=admin).json()["records"]}
    assert projects[MINE] == ["Arun", "Rina"] and projects[OTHER] == ["Rina"]
    client.put(f"/admin/projects/{MINE}/sales-managers", json={"managerIds": [rina]}, headers=admin)
    assert client.get("/admin/settings/sales-managers", headers=admin).json()["records"][0]["projectIds"] == []  # Arun
    assert client.put(f"/admin/settings/sales-managers/{arun}/projects", json={"projectIds": ["nope"]}, headers=admin).status_code == 400


def test_dashboard_leads_brokers_and_projects_are_limited_to_their_projects(client, sf):
    admin = bearer(admin_token(client))
    _, rina = add_manager(client, admin)
    everything = sf.list_enquiries()
    mine = [e for e in everything if e["Project__c"] == MINE]
    assert 0 < len(mine) < len(everything)

    o = client.get("/admin/overview", headers=rina).json()
    assert o["enquiries"] == len(mine) == sum(p["count"] for p in o["pipeline"]) and [p["projectId"] for p in o["byProject"]] == [MINE]
    assert sum(b["stats"]["enquiries"] for b in o["topBrokers"]) <= len(mine)
    assert client.get("/admin/overview", headers=admin).json()["enquiries"] == len(everything)

    leads = client.get("/admin/enquiries", headers=rina).json()["records"]
    assert {e["Id"] for e in leads} == {e["Id"] for e in mine}
    assert client.get("/admin/enquiries", params={"projectId": OTHER}, headers=rina).json()["records"] == []
    assert [p["Id"] for p in client.get("/admin/projects", headers=rina).json()["records"]] == [MINE]

    brokers = client.get("/admin/brokers", headers=rina).json()["records"]
    assert {b["Id"] for b in brokers} == {e["Channel_Partner__c"] for e in mine}
    for b in brokers:
        assert b["stats"]["enquiries"] == sum(1 for e in mine if e["Channel_Partner__c"] == b["Id"])
    detail = client.get(f"/admin/brokers/{brokers[0]['Id']}", headers=rina).json()
    assert detail["stats"] == brokers[0]["stats"]


def test_a_broker_without_leads_in_their_projects_is_hidden(client, sf):
    admin = bearer(admin_token(client))
    _, rina = add_manager(client, admin)
    sf._enquiries = [e for e in sf._enquiries if not (e["Channel_Partner__c"] == "001A1" and e["Project__c"] == MINE)]
    assert "001A1" not in {b["Id"] for b in client.get("/admin/brokers", headers=rina).json()["records"]}
    assert client.get("/admin/brokers/001A1", headers=rina).status_code == 404
    assert client.get("/admin/brokers/001A1", headers=admin).status_code == 200


def test_without_projects_they_see_nothing(client):
    admin = bearer(admin_token(client))
    _, rina = add_manager(client, admin, projects=())
    assert client.get("/admin/overview", headers=rina).json()["enquiries"] == 0
    for path in ("/admin/enquiries", "/admin/projects", "/admin/brokers"):
        assert client.get(path, headers=rina).json()["records"] == [], path


def test_settings_visibility_and_assignments_stay_with_admins(client):
    admin = bearer(admin_token(client))
    manager_id, rina = add_manager(client, admin)
    assert client.get("/admin/settings/sales-managers", headers=rina).status_code == 401
    assert client.put(f"/admin/settings/sales-managers/{manager_id}/projects", json={"projectIds": [MINE, OTHER]}, headers=rina).status_code == 401
    assert client.put(f"/admin/projects/{MINE}/sales-managers", json={"managerIds": []}, headers=rina).status_code == 401
    assert client.put(f"/admin/projects/{MINE}/access", json={"restricted": False}, headers=rina).status_code == 403


def test_they_upload_content_brokers_see_in_the_app(client, mail):
    admin = bearer(admin_token(client))
    _, rina = add_manager(client, admin)
    doc = upload(client, rina).json()
    assert doc["title"] == "Price list" and doc["createdBy"] == "Rina" and doc["extension"] == "pdf"
    upload(client, rina, kind="photo", file=("lobby.png", PNG), title="Lobby")
    upload(client, rina, kind="video", file=("walk.mp4", MP4), title="Walkthrough")
    text_only = upload(client, rina, kind="scheme", file=None, title="Festive offer", description="2% extra brokerage", validUntil="2035-01-31")
    assert text_only.status_code == 201, text_only.text
    upload(client, rina, kind="scheme", file=("offer.pdf", PDF), title="With a leaflet")

    broker = bearer(broker_token(client, mail, ABC_EMAIL))
    p = client.get(f"/projects/{MINE}", headers=broker).json()
    files = {f["Title"]: f for f in p["Files"] if f.get("Kind")}
    assert {t: f["Kind"] for t, f in files.items()} == {"Price list": "document", "Lobby": "photo", "With a leaflet": "scheme"}
    assert p["Videos"][0]["Title"] == "Walkthrough"
    schemes = {s["Title"]: s for s in p["Schemes"]}
    assert schemes["Festive offer"]["Description"] == "2% extra brokerage" and schemes["Festive offer"]["Valid_Until"] == "2035-01-31"
    link = files["Price list"]["DownloadUrl"]
    assert link.startswith("http://localhost:8000/media/")
    assert client.get(link.removeprefix("http://localhost:8000")).content == PDF
    assert client.get(f"/projects/{OTHER}", headers=broker).json()["Schemes"] == []

    # Removed: gone from the app, and the file with it.
    assert client.delete(f"/admin/projects/{MINE}/content/{doc['id']}", headers=rina).status_code == 204
    assert not (media_dir() / link.rsplit("/", 1)[1]).exists()
    assert "Price list" not in {i["title"] for i in client.get(f"/admin/projects/{MINE}/content", headers=rina).json()["records"]}


def test_expired_schemes_are_hidden_from_brokers_only(client, mail):
    from app.models import ProjectContent

    admin = bearer(admin_token(client))
    item = upload(client, admin, kind="scheme", file=None, title="Old offer", description="Ends soon", validUntil="2035-01-31").json()
    with SessionLocal() as db:
        db.get(ProjectContent, item["id"]).valid_until = "2020-01-31"
        db.commit()
    broker = bearer(broker_token(client, mail, ABC_EMAIL))
    assert client.get(f"/projects/{MINE}", headers=broker).json()["Schemes"] == []
    assert client.get(f"/admin/projects/{MINE}/content", headers=admin).json()["records"][0]["expired"] is True


def test_upload_rules(client, mail):
    admin = bearer(admin_token(client))
    _, rina = add_manager(client, admin)
    item = upload(client, admin, OTHER).json()
    # Another project: not theirs to see or change.
    assert upload(client, rina, OTHER).status_code == 404
    assert client.get(f"/admin/projects/{OTHER}/content", headers=rina).status_code == 404
    assert client.delete(f"/admin/projects/{OTHER}/content/{item['id']}", headers=rina).status_code == 404
    assert client.delete(f"/admin/projects/{MINE}/content/{item['id']}", headers=rina).status_code == 404  # nor through their own
    assert client.put(f"/admin/projects/{OTHER}/videos", json={"videos": []}, headers=rina).status_code == 404
    assert client.put(f"/admin/projects/{MINE}/videos", json={"videos": [{"title": "Tour", "url": "https://youtu.be/ScMzIvxBSi4"}]}, headers=rina).status_code == 200
    assert client.put(f"/admin/projects/{MINE}/media/icon", files={"file": ("i.png", PNG)}, headers=rina).status_code == 200
    broker = bearer(broker_token(client, mail, ABC_EMAIL))
    assert upload(client, broker).status_code == 401

    # The bytes decide, not the name.
    bad = upload(client, rina, file=("evil.pdf", b"<html><script>alert(1)</script></html>"))
    assert bad.status_code == 400 and "PDF, Word" in bad.json()["message"]
    assert upload(client, rina, kind="photo").status_code == 400  # a PDF isn't a photo
    assert upload(client, rina, file=None, title="No file").status_code == 400
    assert "Describe the scheme" in upload(client, rina, kind="scheme", file=None, title="Empty").json()["message"]
    assert "already over" in upload(client, rina, kind="scheme", file=None, title="Late", description="x", validUntil="2020-01-01").json()["message"]
    big = upload(client, rina, kind="photo", file=("big.png", PNG + b"0" * (10 * 1024 * 1024)))
    assert big.status_code == 400 and "limit is 10 MB" in big.json()["message"]


def test_hods_run_their_projects_like_an_admin(client):
    admin = bearer(admin_token(client))
    _, rina = add_manager(client, admin, "Rina", role="head")
    arun, _ = add_manager(client, admin, "Arun", ())
    # Visibility, choosing from every broker.
    options = client.get("/admin/broker-options", headers=rina).json()["records"]
    assert "001A1" in {b["Id"] for b in options} and "PAN__c" not in options[0]
    body = {"restricted": True, "brokerIds": ["001A1"]}
    assert client.put(f"/admin/projects/{MINE}/access", json=body, headers=rina).json()["access"]["brokerIds"] == ["001A1"]
    assert client.put(f"/admin/projects/{OTHER}/access", json=body, headers=rina).status_code == 404
    # The settings, who runs which projects, and who has which role, stay with the admins.
    assert client.put(f"/admin/projects/{MINE}/sales-managers", json={"managerIds": [arun]}, headers=rina).status_code == 401
    assert client.get("/admin/settings/sales-managers", headers=rina).status_code == 401
    assert client.put(f"/admin/settings/sales-managers/{arun}/role", json={"role": "head"}, headers=rina).status_code == 401


def test_sales_managers_dont_see_or_decide_registrations(client):
    admin = bearer(admin_token(client))
    maya_id, maya = add_manager(client, admin, "Maya")
    fields = {"account_name": "New Realty", "mobile": "9811155588", "email": "new@r.in", "pan": "ABCDE1234F", "rera_no": "WB/1"}
    reg_id = client.post("/auth/register", json={"fields": fields}).json()["id"]
    assert client.get("/admin/brokers", params={"status": "Pending Approval"}, headers=maya).json()["records"] == []
    assert reg_id not in {b["Id"] for b in client.get("/admin/brokers", headers=maya).json()["records"]}
    assert client.get(f"/admin/brokers/{reg_id}", headers=maya).status_code == 404
    assert client.get("/admin/overview", headers=maya).json()["pendingApprovals"] == 0
    assert client.get("/admin/rera-pending", headers=maya).status_code == 403
    for action, body in (("approve", {"projectIds": [MINE]}), ("reject", {"reason": "No thanks"}), ("rera", {"reraNo": "WB/2"}), ("sync", None)):
        assert client.post(f"/admin/brokers/{reg_id}/{action}", json=body, headers=maya).status_code == 403, action

    # Made an HOD: signed out, and after signing in again it's theirs to decide. Their projects stay.
    changed = client.put(f"/admin/settings/sales-managers/{maya_id}/role", json={"role": "head"}, headers=admin).json()
    assert (changed["role"], changed["projectIds"]) == ("head", [MINE])
    assert client.get("/admin/auth/me", headers=maya).status_code == 401
    maya = bearer(client.post("/admin/auth/login", json={"email": "maya@ambujaneotia.com", "password": "a-long-password"}).json()["token"])
    assert client.post(f"/admin/brokers/{reg_id}/approve", json={"projectIds": ["a0P002"]}, headers=maya).status_code == 200


def test_an_hod_only_opens_documents_of_brokers_they_work_with(client, sf):
    admin = bearer(admin_token(client))
    _, rina = add_manager(client, admin, role="head")
    token = client.post("/auth/register/documents", data={"field": "pan"}, files={"file": ("pan.pdf", PDF)}).json()["token"]
    fields = {"account_name": "Doc Realty", "mobile": "9811155599", "email": "doc@r.in", "pan": "ABCDE1234F", "rera_no": "WB/1"}
    reg_id = client.post("/auth/register", json={"fields": fields, "documents": {"pan": token}}).json()["id"]
    [row] = client.get("/admin/brokers", params={"status": "Pending Approval"}, headers=rina).json()["records"]
    url = f"/admin/documents/{next(d['id'] for d in row['documents'] if d['id'])}"
    assert row["Id"] == reg_id and client.get(url, headers=rina).status_code == 200  # waiting for a decision
    client.post(f"/admin/brokers/{reg_id}/approve", json={"all": True}, headers=admin)
    assert client.get(url, headers=rina).status_code == 404  # approved, and no leads in her projects
    assert client.get(url, headers=admin).status_code == 200


def test_email_only_contacts_become_sales_managers(client):
    admin = bearer(admin_token(client))
    rina, _ = add_manager(client, admin, projects=())
    with SessionLocal() as db:
        db.add_all([
            ProjectSalesManager(sf_project_id=MINE, name="Neha", email="Neha@ambujaneotia.com"),
            ProjectSalesManager(sf_project_id=OTHER, name="Neha", email="neha@ambujaneotia.com"),
            ProjectSalesManager(sf_project_id=MINE, name="Rina", email="rina@ambujaneotia.com"),
            ProjectSalesManager(sf_project_id=MINE, name="Admin", email=ADMIN_EMAIL),
        ])
        db.commit()
        assert merge_contacts(db) == 4 and merge_contacts(db) == 0
        neha = db.query(AdminUser).filter_by(email="neha@ambujaneotia.com").one()
        assert neha.role == "hod" and neha.password_hash == "" and neha.is_active
        assert {(x.sf_project_id, x.hod_id) for x in db.query(ProjectHod)} == {(MINE, neha.id), (OTHER, neha.id), (MINE, rina)}
        assert db.query(AdminUser).filter_by(email=ADMIN_EMAIL).one().role == "admin"
    # No password: emails only, until an admin sets one.
    assert client.post("/admin/auth/login", json={"email": "neha@ambujaneotia.com", "password": ""}).status_code == 401


def test_sales_manager_cant_widen_their_projects(client, sf):
    _, rina = add_manager(client, bearer(admin_token(client)))
    theirs = client.get("/admin/overview", headers=rina).json()
    # Another project chosen: nothing of it, not its figures.
    assert client.get("/admin/overview", params={"projects": OTHER}, headers=rina).json()["enquiries"] == 0
    assert client.get("/admin/enquiries", params={"projects": OTHER}, headers=rina).json()["records"] == []
    mixed = client.get("/admin/overview", params={"projects": f"{OTHER},{MINE}"}, headers=rina).json()
    assert mixed["enquiries"] == theirs["enquiries"]


def test_projects_can_be_chosen_when_adding_someone(client):
    admin = bearer(admin_token(client))
    body = {"name": "Rina", "email": "rina@ambujaneotia.com", "projectIds": [MINE]}
    assert client.post("/admin/settings/sales-managers", json={**body, "projectIds": [MINE, "nope"]}, headers=admin).status_code == 400
    assert client.get("/admin/settings/sales-managers", headers=admin).json()["records"] == []
    assert client.post("/admin/settings/sales-managers", json=body, headers=admin).json()["projectIds"] == [MINE]
    projects = {p["Id"]: [m["name"] for m in p["salesManagers"]] for p in client.get("/admin/projects", headers=admin).json()["records"]}
    assert projects[MINE] == ["Rina"] and projects[OTHER] == []


def test_an_admin_edits_everything_about_a_person(client):
    admin = bearer(admin_token(client))
    rina, as_rina = add_manager(client, admin, "Rina")
    _, as_arun = add_manager(client, admin, "Arun")
    url = f"/admin/settings/sales-managers/{rina}"
    body = {"name": "Rina Sen", "email": "rina@ambujaneotia.com", "role": "sales_manager"}

    # Name and projects: still signed in. Projects left out stay.
    res = client.put(url, json={**body, "projectIds": [MINE, OTHER]}, headers=admin)
    assert res.status_code == 200 and res.json()["name"] == "Rina Sen" and res.json()["projectIds"] == sorted([MINE, OTHER])
    assert client.put(url, json=body, headers=admin).json()["projectIds"] == sorted([MINE, OTHER])
    assert client.get("/admin/overview", headers=as_rina).status_code == 200

    # Nothing is saved when one part is refused.
    assert client.put(url, json={**body, "name": "X Y", "projectIds": ["nope"]}, headers=admin).status_code == 400
    for taken in ("Arun@ambujaneotia.com", ADMIN_EMAIL):
        assert client.put(url, json={**body, "name": "X Y", "email": taken}, headers=admin).status_code == 409
    assert "Rina Sen" in {m["name"] for m in client.get("/admin/settings/sales-managers", headers=admin).json()["records"]}

    # A new email, role and password: signed out, and back in with the new ones.
    new = {**body, "email": "Rina.Sen@ambujaneotia.com", "role": "head", "password": "another-password"}
    assert client.put(url, json=new, headers=admin).json()["role"] == "head"
    assert client.get("/admin/overview", headers=as_rina).status_code == 401
    old = {"email": "rina@ambujaneotia.com", "password": "a-long-password"}
    assert client.post("/admin/auth/login", json=old).status_code == 401
    login = client.post("/admin/auth/login", json={"email": "rina.sen@ambujaneotia.com", "password": "another-password"})
    assert login.status_code == 200

    # Admins only, also not HODs.
    for who in (as_arun, bearer(login.json()["token"])):
        assert client.put(url, json=body, headers=who).status_code == 401


def test_a_new_email_retires_the_links_sent_to_the_old_one(client):
    admin = bearer(admin_token(client))
    rina, _ = add_manager(client, admin, "Rina")
    expires = datetime.now(UTC) + timedelta(days=1)
    with SessionLocal() as db:
        db.add(ReviewLink(token_hash="r" * 64, sf_account_id="001A1", hod_id=rina, expires_at=expires))
        db.commit()

    def used():
        with SessionLocal() as db:
            return db.scalar(select(ReviewLink.used_at).where(ReviewLink.hod_id == rina)) is not None

    body = {"name": "Rina", "email": "rina@ambujaneotia.com", "role": "head"}
    client.put(f"/admin/settings/sales-managers/{rina}", json=body, headers=admin)
    assert not used()
    client.put(f"/admin/settings/sales-managers/{rina}", json={**body, "email": "rina.sen@ambujaneotia.com"}, headers=admin)
    assert used()


def test_salesforce_documents_stay_hidden_from_brokers_until_an_admin_switches_them_on(client, mail):
    admin = bearer(admin_token(client))
    _, rina = add_manager(client, admin)
    broker = bearer(broker_token(client, mail, ABC_EMAIL))
    upload(client, rina)  # the project's own upload is always shown

    def seen(project=MINE):
        p = client.get(f"/projects/{project}", headers=broker).json()
        listed = next(r for r in client.get("/projects", headers=broker).json()["records"] if r["Id"] == project)
        # The list (Brochures tab) and the project's page agree on Salesforce's own documents and files.
        assert (len(p["Documents"]), len([f for f in p["Files"] if not f.get("Kind")])) == (len(listed["Documents"]), len(listed["Files"]))
        return len(p["Documents"]), [f["Title"] for f in p["Files"] if not f.get("Kind")]

    row = next(p for p in client.get("/admin/projects", headers=admin).json()["records"] if p["Id"] == MINE)
    assert row["media"]["showSalesforceDocs"] is False and row["media"]["salesforceDocuments"] > 0
    assert seen() == (0, []) and seen(OTHER) == (0, [])
    assert [f["Title"] for f in client.get(f"/projects/{MINE}", headers=broker).json()["Files"]] == ["Price list"]

    # On for one project only; a sales manager of it can't decide.
    assert client.put(f"/admin/projects/{MINE}/salesforce-documents", json={"show": True}, headers=rina).status_code == 403
    res = client.put(f"/admin/projects/{MINE}/salesforce-documents", json={"show": True}, headers=admin)
    assert res.status_code == 200 and res.json()["media"]["showSalesforceDocs"] is True
    shown_docs, shown_files = seen()
    assert shown_docs > 0 and shown_files
    assert seen(OTHER) == (0, [])

    client.put(f"/admin/projects/{MINE}/salesforce-documents", json={"show": False}, headers=admin)
    assert seen() == (0, [])
