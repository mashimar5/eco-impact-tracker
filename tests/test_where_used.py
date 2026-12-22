"""The PLM service's where-used explosion (recursive CTE) and its API contract."""

from tests.conftest import PLM_KEY

H = {"X-API-Key": PLM_KEY}


def assemblies(plm_http, part):
    r = plm_http.get(f"/parts/{part}/where-used", headers=H)
    assert r.status_code == 200
    return {a["part_number"]: a for a in r.json()["assemblies"]}


def test_part_in_three_assemblies_fans_out_to_top_level(plm_http, fresh):
    wu = assemblies(plm_http, "430-0207")
    assert set(wu) == {"300-0011", "300-0021", "300-0031", "200-0010", "200-0020", "200-0030", "100-0001"}
    assert {p: wu[p]["level"] for p in wu} == {
        "300-0011": 1, "300-0021": 1, "300-0031": 1,
        "200-0010": 2, "200-0020": 2, "200-0030": 2,
        "100-0001": 3,
    }
    top = wu["100-0001"]
    assert top["is_top_level"]
    assert len(top["paths"]) == 3
    # 1 per main PCBA + 2 per power PCBA + 1 per camera PCBA x 2 camera heads
    assert top["qty_per"] == 1 + 2 + 2


def test_quantities_multiply_along_the_path(plm_http, fresh):
    wu = assemblies(plm_http, "510-0042")            # camera bracket: 1 per camera head
    assert wu["200-0030"]["qty_per"] == 1
    assert wu["100-0001"]["qty_per"] == 2            # 2 camera heads per pod


def test_superseded_parent_revisions_are_ignored(plm_http, fresh):
    # Main PCBA rev B used two converters; current rev C uses one. Only rev C counts.
    wu = assemblies(plm_http, "430-0207")
    assert wu["300-0011"]["revision"] == "C"
    assert wu["300-0011"]["qty_per"] == 1


def test_top_level_assembly_is_used_nowhere(plm_http, fresh):
    assert assemblies(plm_http, "100-0001") == {}


def test_unknown_part_is_404(plm_http, fresh):
    assert plm_http.get("/parts/999-9999/where-used", headers=H).status_code == 404


def test_api_key_is_required(plm_http, fresh):
    assert plm_http.get("/ecos").status_code == 401
    assert plm_http.get("/ecos", headers={"X-API-Key": "wrong"}).status_code == 401
    assert plm_http.get("/ecos", headers=H).status_code == 200


def test_eco_status_filter(plm_http, fresh):
    r = plm_http.get("/ecos", headers=H, params={"status": ["draft", "released"]})
    assert [e["eco_number"] for e in r.json()] == ["ECO-1041", "ECO-1042", "ECO-1043", "ECO-1044", "ECO-1045"]
