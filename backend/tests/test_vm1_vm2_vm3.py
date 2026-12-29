# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""VM-1 the frame of the VIT simulation, VM-2 page builds and models in the repository, VM-3 what the simulation loads."""
import hashlib
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main
import release_packaging as rp
import security_config

ROOT = Path(__file__).resolve().parents[2]
SIM = ROOT / "vit_sim"
VENDOR = SIM / "vendor"
PAGE = (SIM / "index.html").read_text(encoding="utf-8")

# The published files of leaflet 1.9.4, mp4-muxer 5.1.3, three 0.160.0, @fontsource/inter 5.3.2 and
# @fontsource/chakra-petch 5.3.1. For a new version, take the files from the npm package and change the hash here.
LIBRARIES = {
    "fonts/chakra-petch-latin-500-normal.woff2": "36ad966cb653de70ba37355c41003b02de8940b2df6cbcd46480a6ad8cadd65d",
    "fonts/chakra-petch-latin-600-normal.woff2": "a5888696e9eb1b4bbbecc8eb3922b8369f49d4bddb72263e033cbd17f399be76",
    "fonts/chakra-petch-latin-700-normal.woff2": "ce5095dc1cb200aaa939e38067a0677018d10e9f26ec38cdcf1557ac524fc775",
    "fonts/inter-latin-400-normal.woff2": "8909904ab6c872eb994093482a88a28eca2cd95912d7b6fecd72103b0dc07edc",
    "fonts/inter-latin-500-normal.woff2": "f3779f1efccc4bdcdf9c0a02ab95bf6bd092ed09c48c08cedc725889edd1d19f",
    "fonts/inter-latin-600-normal.woff2": "f9a06e79cd3a2a20951c0f0e28f66dd0e6d3fda73911d640a2125c8fcb78f21a",
    "images/layers-2x.png": "066daca850d8ffbef007af00b06eac0015728dee279c51f3cb6c716df7c42edf",
    "images/layers.png": "1dbbe9d028e292f36fcba8f8b3a28d5e8932754fc2215b9ac69e4cdecf5107c6",
    "images/marker-icon-2x.png": "00179c4c1ee830d3a108412ae0d294f55776cfeb085c60129a39aa6fc4ae2528",
    "images/marker-icon.png": "574c3a5cca85f4114085b6841596d62f00d7c892c7b03f28cbfa301deb1dc437",
    "images/marker-shadow.png": "264f5c640339f042dd729062cfc04c17f8ea0f29882b538e3848ed8f10edb4da",
    "leaflet.css": "337bfca5cabd03b39815b2700febe2b3b7edf55921c59cd49f88ecb328212303",
    "leaflet.js": "db49d009c841f5ca34a888c96511ae936fd9f5533e90d8b2c4d57596f4e5641a",
    "mp4-muxer.js": "bba88082053511b898c921e71a865478821a674d779ba0c7028c78c921fecaf6",
    "three.min.js": "170c6789f43217c96b3170f4b42fafe135de7f7cd48497a4218f9757ee1d49fa",
}


def policy(path: str) -> dict:
    header = TestClient(main.app, base_url="http://127.0.0.1").get(path).headers["content-security-policy"]
    return {rule.split()[0]: rule.split()[1:] for rule in header.split(";") if rule.strip()}


# ---- VM-3 -------------------------------------------------------------------------------------------------------------
def test_the_libraries_are_the_published_files():
    found = {}
    for path in VENDOR.rglob("*"):
        if path.is_file() and path.name not in {"LICENSES.txt", "fonts.css"}:
            content = path.read_bytes()
            if path.suffix in {".js", ".css"}:
                content = content.replace(b"\r\n", b"\n")  # Git may change line ends
            found[path.relative_to(VENDOR).as_posix()] = hashlib.sha256(content).hexdigest()
    assert found == LIBRARIES


def test_no_script_style_or_font_comes_from_the_internet():
    rules = policy("/vit-sim/index.html")
    for name in ("default-src", "script-src", "style-src", "font-src", "connect-src", "media-src"):
        assert not [v for v in rules[name] if "://" in v or v in {"*", "https:", "http:"}], name
    assert not {"'unsafe-inline'", "'unsafe-eval'", "'strict-dynamic'", "data:", "blob:"} & set(rules["script-src"])
    pictures = {v for v in rules["img-src"] if "://" in v}
    assert pictures == {
        "https://mt1.google.com/vt/", "https://tile.openstreetmap.org",
        "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/",
    }


def test_the_page_names_no_foreign_script_style_or_font():
    texts = {p.name: p.read_text(encoding="utf-8") for p in [*SIM.glob("*.js"), SIM / "index.html", VENDOR / "fonts.css"]}
    hosts = {name: set(re.findall(r"https?://([\w.-]+)", text)) for name, text in texts.items()}
    pictures_and_links = {"mt1.google.com", "server.arcgisonline.com", "tile.openstreetmap.org", "www.openstreetmap.org", "www.w3.org"}
    assert set().union(*hosts.values()) <= pictures_and_links
    assert "importmap" not in PAGE and not re.search(r"\bimport\(", PAGE)


def test_every_library_the_page_asks_for_is_there():
    client = TestClient(main.app, base_url="http://127.0.0.1")
    asked = set(re.findall(r"""["'](vendor/[\w./-]+\.(?:js|css))["']""", PAGE))
    assert asked == {"vendor/leaflet.js", "vendor/leaflet.css", "vendor/three.min.js", "vendor/mp4-muxer.js", "vendor/fonts.css"}
    for sheet in ("leaflet.css", "fonts.css"):
        asked |= {f"vendor/{u}" for u in re.findall(r"url\(([\w./-]+)\)", (VENDOR / sheet).read_text(encoding="utf-8"))}
    assert len(asked) == 14
    kinds = {".js": "javascript", ".css": "text/css", ".png": "image/png", ".woff2": ""}  # browsers do not look at the type of a font
    for name in asked:
        answer = client.get(f"/vit-sim/{name}", headers={"Origin": "null"})
        assert answer.status_code == 200 and answer.headers["access-control-allow-origin"] == "null", name
        assert kinds[Path(name).suffix] in answer.headers["content-type"], name


def test_the_map_and_the_recorder_can_use_their_libraries():
    """A marker without a kind stopped the whole simulation, and mp4-muxer refuses a frame without a duration."""
    assert not re.search(r"lSigDots\.push\(\{(?!kind:)", PAGE)
    assert re.findall(r"new VideoFrame\([^)]*\)", PAGE) == ["new VideoFrame(recCv,{timestamp:tsUs,duration:33333})"]


def test_the_app_page_did_not_get_more_rights():
    rules = policy("/")
    assert [v for v in rules["script-src"] if not v.startswith("'sha256-")] == ["'self'"]
    assert not [v for name in ("script-src", "style-src", "font-src", "img-src", "connect-src") for v in rules[name] if "://" in v]


# ---- VM-1 -------------------------------------------------------------------------------------------------------------
def test_the_frame_has_only_the_rights_it_needs():
    """Scripts, saved recordings, and the link to the map license in a normal window. Header and frame agree."""
    needed = ["allow-scripts", "allow-downloads", "allow-popups", "allow-popups-to-escape-sandbox"]
    assert policy("/vit-sim/index.html")["sandbox"] == needed
    frame = (ROOT / "frontend/src/components/urbanflow/VitLive.jsx").read_text(encoding="utf-8")
    assert re.search(r'FRAME_RIGHTS = "([^"]+)"', frame).group(1).split() == needed
    assert frame.count("<iframe") == 1 and "sandbox={FRAME_RIGHTS}" in frame


def test_the_simulation_listens_to_the_app_only():
    bridge = (SIM / "urbanflow_bridge.js").read_text(encoding="utf-8")
    assert "ev.origin !== location.origin || ev.source !== window.parent" in bridge
    assert "}, location.origin); };" in bridge and "'*'" not in bridge


# ---- VM-2 -------------------------------------------------------------------------------------------------------------
def test_the_built_page_is_complete_and_has_no_old_scripts():
    found = rp.collect(ROOT)
    assert found.old_builds == []
    assert not [p for p in found.problems if "index.html needs" in p]
    assert len([f for f in found.files if re.search(r"/assets/index-[\w-]+\.js$", f)]) == 1


def test_a_page_without_its_script_is_not_released(tmp_path):
    page = tmp_path / rp.PAGE
    (page / "assets").mkdir(parents=True)
    (page / "index.html").write_text('<script src="/assets/index-A.js"></script><link href="/assets/s-B.css">', encoding="utf-8")
    (page / "assets/s-B.css").write_text("", encoding="utf-8")
    assert [p for p in rp.collect(tmp_path).problems] == [
        f"{rp.PAGE}assets/index-A.js: index.html needs this file, but it is missing. Build the page again"]


def test_every_model_is_used_and_known():
    """An unused or unknown model file in the project was the case of yolov8_sim.pt."""
    models = [ROOT / f for f in rp.collect(ROOT).files if f.endswith((".pt", ".torchscript", ".onnx"))]
    assert models
    code = "".join(p.read_text(encoding="utf-8") for p in [*(ROOT / "backend/services").glob("*.py"), *(ROOT / "backend").glob("*.bat")])
    known = {str(v).lower() for v in security_config.KNOWN_MODEL_HASHES.values()}
    for path in models:
        assert path.name in code, f"{path.name}: no code uses it"
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        assert digest in known or digest in code.lower(), path.name  # a start file can name the hash of its model


def test_a_new_build_removes_the_scripts_of_the_last_one(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is not installed")
    shutil.copy(ROOT / "frontend/render_exact_ssr.js", tmp_path)
    (tmp_path / "package.json").write_text('{"type":"module"}', encoding="utf-8")
    for name, text in {
        ".output/public/assets/index-NEW.js": "new", ".output/server/index.mjs": "export default {fetch: async () => new Response('<html>')}",
        "dist/client/assets/index-OLD.js": "old", "dist/client/robots.txt": "keep",
    }.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    subprocess.run([node, "render_exact_ssr.js"], cwd=tmp_path, check=True, capture_output=True, timeout=60)
    assert [p.name for p in (tmp_path / "dist/client/assets").iterdir()] == ["index-NEW.js"]
    assert (tmp_path / "dist/client/index.html").read_text() == "<html>" and (tmp_path / "dist/client/robots.txt").is_file()
    shutil.rmtree(tmp_path / ".output")  # a failed build must not empty the page
    assert subprocess.run([node, "render_exact_ssr.js"], cwd=tmp_path, capture_output=True, timeout=60).returncode != 0
    assert (tmp_path / "dist/client/assets/index-NEW.js").is_file()
