"""Black-box checks against a rehearsal stack, through the TLS edge only (deploy/rehearsal/run.sh drives it).

    python smoke.py <phase> --base https://127.0.0.1:8443 --host maaducare.test --ca ca.crt --state state.json

Phases: `edge` (TLS, headers, SPA, metrics hidden) · `farmer` (two farmers: register, farm, animal, video + photo
upload in chunks, processing by worker + isolated sandbox, signed media range read) · `erase` (operator executes
farmer 2's erasure request; ledger) · `after-restore` (farmer 1's data intact and readable, farmer 2 cannot sign in).
Synthetic media only. Credentials of the rehearsal accounts live only in the throwaway state file.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
VIDEO = ROOT / "backend/tests/fixtures/chrome_mediarecorder_canvas.webm"


class Edge:
    def __init__(self, base: str, host: str, ca: str):
        port = base.rsplit(":", 1)[-1]
        self.c = httpx.Client(base_url=base, verify=ca, timeout=60, headers={"Host": f"{host}:{port}"},
                              follow_redirects=False)
        self.sni = host

    def req(self, method: str, path: str, **kw) -> httpx.Response:
        return self.c.request(method, path, extensions={"sni_hostname": self.sni}, **kw)


def ok(cond: bool, what: str) -> None:
    print(("PASS " if cond else "FAIL ") + what, flush=True)
    if not cond:
        sys.exit(1)


def jpeg_bytes(seed: int) -> bytes:
    import cv2
    import numpy as np

    rng = np.random.default_rng(seed)
    ok_, buf = cv2.imencode(".jpg", rng.integers(0, 255, (480, 640, 3), dtype=np.uint8), [cv2.IMWRITE_JPEG_QUALITY, 90])
    return buf.tobytes()


def register(e: Edge, phone: str, name: str) -> dict:
    r = e.req("POST", "/api/v1/auth/register", json={"phone": phone, "full_name": name, "password": "rehearsal-pass-1",
                                                     "consent_data_storage": True, "preferred_language": "en"})
    ok(r.status_code == 201, f"register {name} → 201 (got {r.status_code})")
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    farm = e.req("POST", "/api/v1/farms", headers=h, json={"name": f"{name} farm", "village": "Rehearsalpatti"}).json()
    animal = e.req("POST", f"/api/v1/farms/{farm['id']}/animals", headers=h,
                   json={"local_id": "R1", "species": "cattle", "name": "Lakshmi"})
    ok(animal.status_code == 201, "create animal")
    return {"phone": phone, "user_id": r.json()["user"]["id"], "h": h, "farm": farm["id"], "animal": animal.json()["id"]}


def upload(e: Edge, f: dict, purpose: str, files: list[tuple[str, str, bytes]]) -> str:
    rec = e.req("POST", "/api/v1/recordings", headers=f["h"], json={
        "animal_id": f["animal"], "purpose": purpose, "consent_storage": True, "client_ref": f"reh{time.time_ns()}"}).json()
    for kind, mime, data in files:
        slot = e.req("POST", f"/api/v1/recordings/{rec['id']}/media", headers=f["h"],
                     json={"kind": kind, "mime_type": mime, "size_bytes": len(data), "capture_source": "camera"})
        ok(slot.status_code == 201, f"media slot {kind}")
        mid, half = slot.json()["id"], len(data) // 2
        for off, chunk in ((0, data[:half]), (half, data[half:])):  # two chunks: exercises resume offsets
            r = e.req("PUT", f"/api/v1/media/{mid}/chunk?offset={off}", headers={**f["h"],
                      "Content-Type": "application/octet-stream"}, content=chunk)
            ok(r.status_code == 200, f"chunk @{off}")
        r = e.req("POST", f"/api/v1/media/{mid}/complete", headers=f["h"])
        ok(r.status_code == 200 and r.json()["upload_status"] == "stored", f"complete {kind} → stored")
    ok(e.req("POST", f"/api/v1/recordings/{rec['id']}/submit", headers=f["h"]).status_code == 200, "submit")
    deadline, status = time.time() + 180, None
    while time.time() < deadline:
        status = e.req("GET", f"/api/v1/recordings/{rec['id']}", headers=f["h"]).json()["status"]
        if status in ("COMPLETED", "INCONCLUSIVE", "FAILED", "REJECTED"):
            break
        time.sleep(3)
    ok(status in ("COMPLETED", "INCONCLUSIVE"), f"worker + sandbox processed {purpose} recording → {status}")
    return rec["id"]


def check_media(e: Edge, f: dict, rec_id: str) -> None:
    rec = e.req("GET", f"/api/v1/recordings/{rec_id}", headers=f["h"]).json()
    m = rec["media"][0]
    r = e.req("GET", m["url"].replace("https://", "").split("/", 1)[1] if m["url"].startswith("http") else m["url"],
              headers={"Range": "bytes=0-99"})
    ok(r.status_code == 206 and len(r.content) == 100, f"signed media link range read via edge ({r.status_code})")


def phase_edge(e: Edge, _: dict) -> None:
    r = e.req("GET", "/api/ready")
    ok(r.status_code == 200, f"/api/ready through TLS edge ({r.status_code} {r.text[:80]})")
    ok("max-age=31536000" in r.headers.get("strict-transport-security", ""), "HSTS header")
    ok(r.headers.get("x-content-type-options") == "nosniff", "nosniff header")
    ok("server" not in {k.lower() for k in r.headers if r.headers[k].lower().startswith("caddy")}, "Server header removed")
    spa = e.req("GET", "/animals")
    ok(spa.status_code == 200 and "<div id=\"root\">" in spa.text, "SPA deep link served by web")
    ok(e.req("GET", "/api/internal/metrics").status_code == 404, "metrics not reachable from the edge")
    ok(e.req("GET", "/docs").status_code in (404, 200) and "swagger" not in e.req("GET", "/docs").text.lower(),
       "API docs disabled")


def phase_farmer(e: Edge, st: dict) -> None:
    base = str(int(time.time()))[-6:]
    f1, f2 = register(e, "97" + base + "01", "Rehearsal Farmer One"), register(e, "97" + base + "02", "Rehearsal Farmer Two")
    st["f1"] = {**f1, "video_rec": upload(e, f1, "mobility", [("video", "video/webm", VIDEO.read_bytes())]),
                "photo_rec": upload(e, f1, "health", [("image", "image/jpeg", jpeg_bytes(1))])}
    st["f2"] = {**f2, "photo_rec": upload(e, f2, "health", [("image", "image/jpeg", jpeg_bytes(2))])}
    check_media(e, f1, st["f1"]["video_rec"])
    other = e.req("GET", f"/api/v1/recordings/{st['f1']['video_rec']}", headers=f2["h"])
    ok(other.status_code == 404, "farmer 2 cannot read farmer 1's recording (404)")
    pr = e.req("POST", "/api/v1/privacy/requests", headers=f2["h"], json={"kind": "erasure"})
    ok(pr.status_code == 201, "farmer 2 files an erasure request")
    st["f2"]["erasure_request"] = pr.json()["id"]


def login(e: Edge, phone: str, pw: str) -> dict:
    r = e.req("POST", "/api/v1/auth/login", json={"phone": phone, "password": pw})
    ok(r.status_code == 200, f"login {phone[-4:]} ({r.status_code})")
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def phase_erase(e: Edge, st: dict) -> None:
    h = login(e, st["operator"]["phone"], st["operator"]["password"])
    rid = st["f2"]["erasure_request"]
    r = e.req("POST", f"/api/v1/admin/privacy/requests/{rid}/erase", headers=h, json={"confirm": "ERASE"})
    ok(r.status_code == 200, f"operator executes erasure ({r.status_code} {r.text[:120]})")
    ok(e.req("POST", "/api/v1/auth/login", json={"phone": st["f2"]["phone"], "password": "rehearsal-pass-1"}).status_code == 401,
       "erased farmer can no longer sign in")


def phase_after_restore(e: Edge, st: dict) -> None:
    h = login(e, st["f1"]["phone"], "rehearsal-pass-1")
    f1 = {**st["f1"], "h": h}
    for key in ("video_rec", "photo_rec"):
        r = e.req("GET", f"/api/v1/recordings/{st['f1'][key]}", headers=h)
        ok(r.status_code == 200 and r.json()["status"] in ("COMPLETED", "INCONCLUSIVE"), f"farmer 1 {key} restored")
    check_media(e, f1, st["f1"]["video_rec"])
    ok(e.req("POST", "/api/v1/auth/login", json={"phone": st["f2"]["phone"], "password": "rehearsal-pass-1"}).status_code == 401,
       "erased farmer 2 stays erased after restore")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("phase", choices=["edge", "farmer", "erase", "after-restore"])
    ap.add_argument("--base", required=True)
    ap.add_argument("--host", required=True)
    ap.add_argument("--ca", required=True)
    ap.add_argument("--state", required=True)
    a = ap.parse_args()
    sp = Path(a.state)
    state = json.loads(sp.read_text()) if sp.exists() else {}
    {"edge": phase_edge, "farmer": phase_farmer, "erase": phase_erase, "after-restore": phase_after_restore}[a.phase](
        Edge(a.base, a.host, a.ca), state)
    sp.write_text(json.dumps(state))
