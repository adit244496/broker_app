"""Admin control over which brokers see which project."""

from conftest import ABC_EMAIL, admin_token, bearer, broker_token

SKYLINE_EMAIL = "contact@skylinerealty.in"  # Skyline Realty, 001A2, active in the demo data
ABC = "001A1"


def _ids(client, token):
    return {p["Id"] for p in client.get("/projects", headers=token).json()["records"]}


def _set(client, admin, project, restricted, broker_ids=()):
    return client.put(f"/admin/projects/{project}/access", headers=admin, json={"restricted": restricted, "brokerIds": list(broker_ids)})


def _lead(project):
    return {"FirstName": "Asha", "LastName": "Roy", "MobilePhone": "9876501234", "Project__c": project,
            "Preferred_Site_Visit_Date__c": "2030-01-15"}


def test_projects_are_open_to_all_brokers_by_default(client, mail):
    admin = bearer(admin_token(client))
    records = client.get("/admin/projects", headers=admin).json()["records"]
    assert records and all(r["access"] == {"restricted": False, "brokerIds": []} for r in records)
    assert _ids(client, bearer(broker_token(client, mail, ABC_EMAIL))) == {r["Id"] for r in records}


def test_restricted_project_is_seen_only_by_selected_brokers(client, mail):
    admin = bearer(admin_token(client))
    abc = bearer(broker_token(client, mail, ABC_EMAIL))
    skyline = bearer(broker_token(client, mail, SKYLINE_EMAIL))

    res = _set(client, admin, "a0P001", True, [ABC])
    assert res.status_code == 200, res.text
    assert res.json()["access"] == {"restricted": True, "brokerIds": [ABC]}

    assert "a0P001" in _ids(client, abc)
    assert "a0P001" not in _ids(client, skyline)
    assert client.get("/projects/a0P001", headers=skyline).status_code == 404
    assert client.post("/enquiries", headers=skyline, json=_lead("a0P001")).status_code == 422
    assert client.post("/enquiries", headers=abc, json=_lead("a0P001")).status_code == 201

    # Back to everyone.
    assert _set(client, admin, "a0P001", False, [ABC]).json()["access"] == {"restricted": False, "brokerIds": []}
    assert "a0P001" in _ids(client, skyline)


def test_restricted_with_nobody_hides_the_project(client, mail):
    admin = bearer(admin_token(client))
    abc = bearer(broker_token(client, mail, ABC_EMAIL))
    _set(client, admin, "a0P002", True)
    assert "a0P002" not in _ids(client, abc)
    listed = {r["Id"]: r["access"] for r in client.get("/admin/projects", headers=admin).json()["records"]}
    assert listed["a0P002"] == {"restricted": True, "brokerIds": []}


def test_access_changes_are_validated_and_admin_only(client, mail):
    admin = bearer(admin_token(client))
    assert _set(client, admin, "a0P999", True, [ABC]).status_code == 404
    assert _set(client, admin, "a0P001", True, ["001ZZZZZZZZZZZZ"]).status_code == 400
    assert _set(client, admin, "a0P001", True, ["x' OR 1=1"]).status_code == 422
    broker = bearer(broker_token(client, mail, ABC_EMAIL))
    assert _set(client, broker, "a0P001", True, [ABC]).status_code == 401


# ---------- A broker's own list of projects ----------

BROKER = {"account_name": "New Realty", "mobile": "9811155588", "email": "new@r.in", "pan": "ABCDE1234F", "rera_no": "WB/1"}


def _register(client):
    return client.post("/auth/register", json={"fields": BROKER}).json()["id"]


def _approve(client, who, reg_id, **body):
    return client.post(f"/admin/brokers/{reg_id}/approve", json=body, headers=who)


def test_the_projects_chosen_at_approval_are_all_the_broker_sees(client, mail):
    admin = bearer(admin_token(client))
    reg_id = _register(client)
    assert _approve(client, admin, reg_id).status_code == 400  # none chosen
    assert _approve(client, admin, reg_id, projectIds=["nope"]).status_code == 400
    account = _approve(client, admin, reg_id, projectIds=["a0P001"]).json()["salesforceId"]

    broker = bearer(broker_token(client, mail, "new@r.in"))
    assert _ids(client, broker) == {"a0P001"}  # the lead form's and the brochures' list
    assert client.get("/projects/a0P002", headers=broker).status_code == 404
    assert client.post("/enquiries", headers=broker, json=_lead("a0P002")).status_code == 422
    assert client.post("/enquiries", headers=broker, json=_lead("a0P001")).status_code == 201

    # Changed later.
    url = f"/admin/brokers/{account}"
    assert client.get(url, headers=admin).json()["projectAccess"] == {"all": False, "projectIds": ["a0P001"]}
    assert client.put(f"{url}/projects", json={"projectIds": ["a0P002"]}, headers=admin).json() == {"all": False, "projectIds": ["a0P002"]}
    assert _ids(client, broker) == {"a0P002"}
    every = {p["Id"] for p in client.get("/admin/projects", headers=admin).json()["records"]}
    assert client.put(f"{url}/projects", json={"all": True}, headers=admin).json()["all"] is True
    assert _ids(client, broker) == every
    assert client.put(f"{url}/projects", json={"all": True}, headers=broker).status_code == 401


def test_brokers_from_before_see_everything_until_someone_chooses(client, mail):
    admin = bearer(admin_token(client))
    assert client.get(f"/admin/brokers/{ABC}", headers=admin).json()["projectAccess"]["all"] is True
    client.put(f"/admin/brokers/{ABC}/projects", json={"projectIds": []}, headers=admin)
    assert _ids(client, bearer(broker_token(client, mail, ABC_EMAIL))) == set()


def test_a_brokers_list_and_a_projects_visibility_stay_in_step(client, mail):
    admin = bearer(admin_token(client))
    abc = bearer(broker_token(client, mail, ABC_EMAIL))
    _set(client, admin, "a0P001", True, ["001A2"])
    # Choosing a limited project for a broker lets them in, unticking takes them out.
    client.put(f"/admin/brokers/{ABC}/projects", json={"projectIds": ["a0P001"]}, headers=admin)
    assert _ids(client, abc) == {"a0P001"}
    client.put(f"/admin/brokers/{ABC}/projects", json={"projectIds": ["a0P002"]}, headers=admin)
    access = {r["Id"]: r["access"] for r in client.get("/admin/projects", headers=admin).json()["records"]}
    assert access["a0P001"]["brokerIds"] == ["001A2"] and _ids(client, abc) == {"a0P002"}
    # Selecting the broker on the project adds it to their list.
    _set(client, admin, "a0P001", True, [ABC])
    assert _ids(client, abc) == {"a0P001", "a0P002"}


def test_hods_choose_among_their_own_projects(client, mail):
    from test_sales_managers import add_manager

    admin = bearer(admin_token(client))
    _, rina = add_manager(client, admin, "Rina", ("a0P002",), role="head")
    _, arun = add_manager(client, admin, "Arun", ("a0P001",), role="head")
    _, maya = add_manager(client, admin, "Maya", ("a0P002",))
    reg_id = _register(client)
    for bad in ({"all": True}, {"projectIds": ["a0P001"]}, {}):
        assert _approve(client, rina, reg_id, **bad).status_code == 400, bad
    account = _approve(client, rina, reg_id, projectIds=["a0P002"]).json()["salesforceId"]
    broker = bearer(broker_token(client, mail, "new@r.in"))
    assert _ids(client, broker) == {"a0P002"}

    # Hers to change, also before the first lead; not another project's HOD's, nor a sales manager's.
    url = f"/admin/brokers/{account}/projects"
    assert account in {b["Id"] for b in client.get("/admin/brokers", headers=rina).json()["records"]}
    assert client.put(url, json={"projectIds": ["a0P001"]}, headers=arun).status_code == 404
    assert client.put(url, json={"projectIds": []}, headers=maya).status_code == 403
    # The projects she doesn't run stay as the admin set them, and she isn't told about them.
    client.put(url, json={"projectIds": ["a0P001", "a0P002"]}, headers=admin)
    assert client.get(f"/admin/brokers/{account}", headers=rina).json()["projectAccess"]["projectIds"] == ["a0P002"]
    assert client.put(url, json={"projectIds": []}, headers=rina).json()["projectIds"] == []
    assert _ids(client, broker) == {"a0P001"}


def test_the_choice_survives_salesforce_refusing_the_account_at_first(client, mail, sf, monkeypatch):
    from app.salesforce.base import SalesforceError

    admin = bearer(admin_token(client))
    _set(client, admin, "a0P001", True, ["001A2"])
    reg_id = _register(client)

    def refuse(*_, **__):
        raise SalesforceError("Down")

    with monkeypatch.context() as m:
        m.setattr(sf, "create_partner", refuse)
        assert "syncError" in _approve(client, admin, reg_id, projectIds=["a0P001"]).json()
    assert client.post(f"/admin/brokers/{reg_id}/sync", headers=admin).status_code == 200
    assert _ids(client, bearer(broker_token(client, mail, "new@r.in"))) == {"a0P001"}


def test_projects_are_chosen_on_the_emails_page_too(client, mail):
    import re

    _register(client)
    text = next(m["text"] for m in mail.sent if m["subject"].startswith("New broker registration"))
    token = re.search(r"token=([\w-]+)&action=approve", text).group(1)
    page = client.get(f"/broker-review/review?token={token}").text
    assert 'name="projects" value="a0P001"' in page and "All projects, also ones added later" in page
    refused = client.post("/broker-review/review", data={"token": token, "decision": "approve"})
    assert refused.status_code == 422 and "Choose at least one project" in refused.text
    done = client.post("/broker-review/review", data={"token": token, "decision": "approve", "projects": ["a0P001", "a0P002"]})
    assert done.status_code == 200
    assert _ids(client, bearer(broker_token(client, mail, "new@r.in"))) == {"a0P001", "a0P002"}
