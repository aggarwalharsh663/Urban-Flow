# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""UF-21: what the documents say must be true for this code. Also: old page builds are not released."""

import ast
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

import release_packaging as rp
import security_config as sc
from services import detection, planning, video_tracker

DOCS = [
    "README.md", "README.txt", "README-WINDOWS-APP.md", "RELEASE_NOTES.md", "SECURITY.md", "VIT-DEMO.md",
    ".urban_flow/docs/REMOTE_DEVELOPMENT.md", "simulator/README.md", "vit_sim/README.md",
]
PRESENT = [name for name in DOCS if (ROOT / name).exists()]


def doc(name: str) -> str:
    path = ROOT / name
    if not path.exists():
        pytest.skip(f"{name} is not part of this copy")
    return path.read_text(encoding="utf-8")


# ---- claims that were wrong ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("claim", [
    r"all \d+ findings[^.]*remediated", r"zero external internet", r"100% offline", r"100% identical", r"zero orphan",
    r"USTC", r"uninstall\.bat", r"backend\.main:app", r"--host 0\.0\.0\.0", r"100% free forever", r"\b350 tests",
    r"XSS-immune", r"single middle-frame", r"all ai models pre-installed", r"production[- ]ready", r"100% secure",
])
def test_a_wrong_claim_does_not_come_back(claim):
    assert [name for name in PRESENT if re.search(claim, doc(name), re.I)] == []


@pytest.mark.parametrize("claim", ["Webster", "eliminate intersection congestion", "Zero-Cloud", "Production Release", "2-second all-red"])
def test_the_app_does_not_make_wrong_claims(claim):
    loaded = [path for rel, path in rp.collect(ROOT).files.items() if rel.startswith(rp.PAGE) and path.suffix in (".js", ".html")]
    assert len(loaded) > 2
    for path in [*(ROOT / "frontend/src").rglob("*.[jt]sx"), *loaded]:
        assert claim not in path.read_text(encoding="utf-8", errors="replace"), path.name


# ---- numbers and names come from the code ------------------------------------------------------------------------------
def test_model_order_and_included_model():
    text = doc("README.md")
    order = ", ".join(f"`{name}`" for name in detection.MODEL_FILES)
    assert text.count(order) == 2
    assert (ROOT / "backend/yolov8n.pt").is_file() and "`backend/urbanflow_india.pt` and `backend/yolov8n.pt` are included" in text
    assert (ROOT / "backend" / detection.INDIA_MODEL_FILE).is_file()
    for name in ("README.txt", "VIT-DEMO.md"):
        assert "yolov8n" in doc(name)


def test_limits_in_the_security_document():
    text = doc("SECURITY.md")
    assert f"Max video duration {sc.MAX_VIDEO_DURATION_SECONDS:.0f}s, max {sc.MAX_VIDEO_FRAMES} frames" in text
    assert f"{sc.MAX_IMAGE_WIDTH} x {sc.MAX_IMAGE_HEIGHT} px" in text and f"{sc.MAX_IMAGE_PIXELS:,} pixels" in text
    assert f"{sc.MAX_STORAGE_BYTES // 2**20} MB" in text
    assert f"(> {sc.UPLOAD_RETENTION_HOURS}h)" in text and f"(> {sc.REPORT_RETENTION_HOURS}h)" in text


def test_limits_in_the_readme():
    text = doc("README.md")
    assert f"{sc.MAX_UPLOAD_SIZE_BYTES // 2**20} MB, or {sc.MAX_VIDEO_UPLOAD_SIZE_BYTES // 2**20} MB for each" in text
    assert f"capped at {sc.MAX_VEHICLE_COUNT:,}" in text
    line = json.loads((ROOT / "backend/camera_geometry.json").read_text(encoding="utf-8"))["default"]["stop_line_y"]
    assert f"a fixed line at {line:.0%} of the height" in text
    assert f"about {video_tracker.JUNCTION_VIDEO_SAMPLE_FPS:.0f} per second, up to {video_tracker.JUNCTION_VIDEO_MAX_FRAMES}" in text
    assert sc.ALLOWED_IMAGE_EXTENSIONS == {".jpg", ".jpeg", ".png"} and "choose a JPG/JPEG/PNG junction image" in text


def test_the_signal_rule_in_the_app():
    text = (ROOT / "frontend/src/components/urbanflow/App.jsx").read_text(encoding="utf-8")
    assert "10–65% of the green time · 120-second cycle by default · 3-second yellow per phase, no all-red time" in text
    assert (planning.DEFAULT_GREEN_BUDGET, planning.DEFAULT_YELLOW_SECONDS, planning.DEFAULT_ALL_RED_SECONDS) == (120, 3, 0)
    for budget in (108, 200, 400):
        times = planning.calculate_green_times({"North": 1000, "South": 0, "East": 0, "West": 0}, budget)
        assert max(times.values()) <= budget * 0.65 and min(times.values()) >= int(budget * 0.10)


def test_documented_addresses_exist():
    def plain(found):
        return {(method.upper(), re.sub(r"{.*?}", "{}", path)) for method, path in found}

    routes = plain(re.findall(r'@app\.(get|post|put|delete)\("([^"]+)"', (ROOT / "backend/main.py").read_text(encoding="utf-8")))
    named = plain(re.findall(r"`(GET|POST|PUT|DELETE) (/[^\s`]*)`", doc("README.md") + doc("SECURITY.md"))) - {("GET", "/")}
    assert len(named) >= 12 and named <= routes


# ---- instructions ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name", PRESENT)
def test_files_named_in_the_documents_exist(name):
    text, base = doc(name), (ROOT / name).parent
    files = re.findall(r"`([\w ./\\()-]+\.(?:bat|ps1|vbs|py|cjs))`", text)
    files += re.findall(r"(?m)^\s*(?:\.venv/bin/)?python\s+([\w/.\\-]+\.py)", text)
    folders = [ROOT, base, *(ROOT / f for f in ("backend", "backend/tests", "backend/services", "simulator/simulation", "simulator/main", "frontend", "frontend/electron", "blender"))]
    if not (ROOT / "simulator").is_dir():  # the VIT edition: parts of the add-on and of the training tools
        files = [f for f in files if f not in ("backend/sim_bridge_client.py", "proof_report.py")]
    for file in {f.replace("\\", "/").split("python ")[-1].removeprefix("py ").removeprefix("npx electron ").removeprefix("./").strip() for f in files}:
        assert any((folder / file).is_file() for folder in folders), file


def test_the_server_command_of_the_remote_guide_starts_the_app(tmp_path):
    guide = doc(".urban_flow/docs/REMOTE_DEVELOPMENT.md")
    commands = re.findall(r"-m uvicorn [^`\n]*", guide)
    assert len(commands) == 2
    for command in commands:
        assert command == "-m uvicorn main:app --app-dir backend --host 127.0.0.1 --port 8000 --no-proxy-headers"
    code = "import sys; sys.path.insert(0, 'backend'); from uvicorn.importer import import_from_string as load; load('main:app')"
    run = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env={**os.environ, "URBAN_FLOW_DATA_DIR": str(tmp_path)},
                         capture_output=True, text=True, timeout=100)
    assert run.returncode == 0, run.stderr[-500:]


def test_the_cloud_computer_matches_the_guide():
    path = ROOT / ".devcontainer/devcontainer.json"
    if not path.exists():
        pytest.skip("not part of this copy")
    config, guide = json.loads(path.read_text(encoding="utf-8")), doc(".urban_flow/docs/REMOTE_DEVELOPMENT.md")
    port = int(re.search(r"port: (\d+)", (ROOT / "frontend/vite.config.ts").read_text(encoding="utf-8"))[1])
    assert config["forwardPorts"] == [8000, port] and f"**Port {port}**" in guide and "3000" not in guide
    assert f"Python {re.search(r'python:(3[.][0-9]+)', config['image'])[1]}" in guide
    assert "backend/requirements-dev.txt" in (ROOT / ".devcontainer/post-create.sh").read_text(encoding="utf-8")


def test_the_simulation_uses_only_the_outside_servers_in_the_document():
    page = (ROOT / "vit_sim/index.html").read_text(encoding="utf-8")
    named = doc("SECURITY.md").split("\n## 6.")[1].split("\n## 7.")[0]
    known = {
        "fonts.googleapis.com": "Google", "mt1.google.com": "Google", "unpkg.com": "unpkg", "cdn.jsdelivr.net": "jsDelivr",
        "server.arcgisonline.com": "Esri", "tile.openstreetmap.org": "OpenStreetMap", "www.openstreetmap.org": "OpenStreetMap",
    }
    for host in set(re.findall(r"https://([\w.-]+)", page)):
        assert known.get(host, "new server") in named, host
    assert '<script src="vendor/three.min.js">' in page, "starts without internet"


# ---- "Python 3.10 or newer" ---------------------------------------------------------------------------------------------
def test_no_function_that_is_newer_than_the_documented_python():
    """isjunction (3.12) and file_digest (3.11) made the cleanup and every video fail on an older Python."""
    newer = {"file_digest", "batched", "isjunction", "TaskGroup", "tomllib", "StrEnum", "ExceptionGroup"}
    for path in [*(ROOT / "backend").glob("*.py"), *(ROOT / "backend/services").glob("*.py"), *(ROOT / "simulator").rglob("*.py")]:
        tree = ast.parse(path.read_text(encoding="utf-8-sig"), feature_version=(3, 10))
        guarded = {id(n) for i in ast.walk(tree) if isinstance(i, ast.If) and "hasattr" in ast.dump(i.test) for n in ast.walk(i)}
        used = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute) and id(n) not in guarded}
        assert not used & newer, path.name


@pytest.mark.parametrize("old_python", [False, True])
def test_a_junction_is_recognised_on_every_python(tmp_path, monkeypatch, old_python):
    real, link = tmp_path / "real", tmp_path / "link"
    real.mkdir()
    if sys.platform == "win32":
        import _winapi
        _winapi.CreateJunction(str(real), str(link))
    else:
        link.symlink_to(real, target_is_directory=True)
    if old_python:
        monkeypatch.delattr(os.path, "isjunction", raising=False)
    assert sc.is_real_folder(real) and not sc.is_real_folder(link) and not sc.is_real_folder(tmp_path / "missing")


def test_the_content_stamp_of_a_video_on_an_old_python(tmp_path, monkeypatch):
    monkeypatch.delattr(hashlib, "file_digest", raising=False)
    content = os.urandom(3 * 1024 * 1024 + 7)
    (tmp_path / "a.mp4").write_bytes(content)
    assert video_tracker._content_stamp(tmp_path / "a.mp4") == hashlib.sha256(content).hexdigest()


# ---- old page builds (named by the later audit under UF-22 to UF-25) ------------------------------------------------------
def put(base: Path, files: dict) -> Path:
    for name, content in files.items():
        (base / name).parent.mkdir(parents=True, exist_ok=True)
        (base / name).write_text(content, encoding="utf-8")
    return base


def test_only_scripts_that_the_page_can_load_are_released(tmp_path):
    put(tmp_path / rp.PAGE, {
        "index.html": '<script src="/assets/index-NEW.js"></script>', "robots.txt": "", "favicon.ico": "",
        "assets/index-NEW.js": 'import("./part-NEW.js")', "assets/part-NEW.js": 'css("style-NEW.css")',
        "assets/style-NEW.css": "url(font-NEW.woff2)", "assets/font-NEW.woff2": "",
        "assets/index-OLD.js": 'import("./part-OLD.js")', "assets/part-OLD.js": "",
    })
    found = rp.collect(tmp_path)
    assert {rel.removeprefix(rp.PAGE) for rel in found.files} == {
        "index.html", "robots.txt", "favicon.ico",
        "assets/index-NEW.js", "assets/part-NEW.js", "assets/style-NEW.css", "assets/font-NEW.woff2",
    }
    assert found.old_builds == [rp.PAGE + "assets/index-OLD.js", rp.PAGE + "assets/part-OLD.js"]


def test_a_secret_in_an_old_script_still_stops_the_build(tmp_path):
    put(tmp_path, {**dict.fromkeys(rp.REQUIRED, "ok"), rp.PAGE + "assets/index-OLD.js": 'var e={apiKey:"u7Hq2LmZ9sXcV4bN1kRtY6wPeD3gFjA8"};'})
    with pytest.raises(rp.ReleaseBlocked, match="index-OLD.js: contains a"):
        rp.select_release(tmp_path, report=lambda text: None)


def test_scripts_that_load_each_other_do_not_hang(tmp_path):
    put(tmp_path / rp.PAGE, {"index.html": "a.js", "assets/a.js": "b.js", "assets/b.js": "a.js"})
    assert len(rp.collect(tmp_path).files) == 3


def test_the_real_page_is_complete_and_has_one_build():
    files = [rel for rel in rp.collect(ROOT).files if rel.startswith(rp.PAGE + "assets/")]
    assert len([rel for rel in files if "/index-" in rel]) == 1
    names = {Path(rel).name for rel in files}
    for rel in [*files, rp.PAGE + "index.html"]:
        text = (ROOT / rel).read_text(encoding="utf-8", errors="replace")
        assert set(re.findall(r"assets/([\w.-]+\.(?:js|css))", text)) <= names, rel


def test_a_build_removes_the_files_of_the_last_one(tmp_path):
    if not shutil.which("node"):
        pytest.skip("Node.js is not installed")
    shutil.copy(ROOT / "frontend/render_exact_ssr.js", tmp_path)
    put(tmp_path, {
        "package.json": '{"type": "module"}', "dist/client/assets/index-OLD.js": "old",
        ".output/server/index.mjs": "export default { fetch: async () => new Response('new page') }",
    })

    def build() -> int:
        return subprocess.run(["node", "render_exact_ssr.js"], cwd=tmp_path, capture_output=True, timeout=60).returncode

    assert build() != 0 and (tmp_path / "dist/client/assets/index-OLD.js").exists(), "without a new build, the old one stays"
    put(tmp_path, {".output/public/assets/index-NEW.js": "new"})
    assert build() == 0
    assert [p.name for p in (tmp_path / "dist/client/assets").iterdir()] == ["index-NEW.js"]
    assert (tmp_path / "dist/client/index.html").read_text(encoding="utf-8") == "new page"
