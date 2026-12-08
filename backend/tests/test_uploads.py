"""Logo-Upload: Typprüfung anhand des Inhalts, Größe, Mandantentrennung."""
import io

from PIL import Image


def _png(w=40, h=20) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (200, 30, 30)).save(buf, format="PNG")
    return buf.getvalue()


def _company_id(client):
    return client.get("/api/auth/me").json()["company_id"]


def test_logo_upload_and_get(client, demo):
    client.login("admin@demo.local", demo["password"])
    cid = _company_id(client)
    r = client.post(f"/api/companies/{cid}/logo", files={"file": ("logo.png", _png(), "image/png")})
    assert r.status_code == 200, r.text
    assert r.json()["has_logo"] is True
    r = client.get(f"/api/companies/{cid}/logo")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert r.content.startswith(b"\x89PNG")
    assert client.delete(f"/api/companies/{cid}/logo").status_code == 204
    assert client.get(f"/api/companies/{cid}/logo").status_code == 404


def test_logo_rejects_wrong_type_even_with_png_name(client, demo):
    client.login("admin@demo.local", demo["password"])
    cid = _company_id(client)
    r = client.post(f"/api/companies/{cid}/logo", files={"file": ("logo.png", b"%PDF-1.7 fake", "image/png")})
    assert r.status_code == 415
    r = client.post(f"/api/companies/{cid}/logo", files={"file": ("x.png", b"<svg onload=alert(1)>", "image/png")})
    assert r.status_code == 415


def test_logo_rejects_broken_png(client, demo):
    client.login("admin@demo.local", demo["password"])
    cid = _company_id(client)
    r = client.post(f"/api/companies/{cid}/logo", files={"file": ("x.png", b"\x89PNG\r\n\x1a\nkaputt", "image/png")})
    assert r.status_code == 400


def test_logo_only_admin_and_own_company(client, demo):
    client.login("admin@demo.local", demo["password"])
    cid = _company_id(client)
    client.post(f"/api/companies/{cid}/logo", files={"file": ("logo.png", _png(), "image/png")})
    m = type(client)()
    m.login("monteur@demo.local", demo["password"])
    assert m.post(f"/api/companies/{cid}/logo", files={"file": ("l.png", _png(), "image/png")}).status_code == 403
    assert m.get(f"/api/companies/{cid}/logo").status_code == 200  # Ansehen darf jeder der Firma
    f = type(client)()
    f.login("admin@fremd.local", demo["password"])
    assert f.get(f"/api/companies/{cid}/logo").status_code == 404
    assert f.post(f"/api/companies/{cid}/logo", files={"file": ("l.png", _png(), "image/png")}).status_code == 404


def test_request_size_limit(client, demo):
    client.login("admin@demo.local", demo["password"])
    cid = _company_id(client)
    big = b"\x89PNG\r\n\x1a\n" + b"0" * (6 * 1024 * 1024)
    r = client.post(f"/api/companies/{cid}/logo", files={"file": ("big.png", big, "image/png")})
    assert r.status_code == 413
