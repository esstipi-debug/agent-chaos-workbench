"""Gate (d): Live black-box external agent hitting real uvicorn HTTP + MCP endpoints."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parents[1]
EXTERNAL_SCRIPT = REPO_ROOT / "examples" / "external_http_agent.py"


def _free_local_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_live_blackbox_external_agent_and_dark_web_ui() -> None:
    port = _free_local_port()
    base_url = f"http://127.0.0.1:{port}"
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT / "src")
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "chaos_workbench.cli",
            "serve",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    try:
        with httpx.Client(timeout=5.0, trust_env=False) as client:
            ready = False
            for _ in range(80):
                if proc.poll() is not None:
                    break
                try:
                    r = client.get(f"{base_url}/api/v1/health", timeout=0.5)
                    if r.status_code == 200:
                        ready = True
                        break
                except Exception:
                    time.sleep(0.1)
            if not ready:
                proc.terminate()
                out, err = proc.communicate(timeout=3)
                raise AssertionError(f"Local uvicorn workbench failed to start:\n{out}\n{err}")

            # Verify dark-mode web UI HTML, CSS, and JS assets serve cleanly
            ui_res = client.get(f"{base_url}/")
            assert ui_res.status_code == 200
            assert "Agent Chaos Workbench" in ui_res.text
            css_res = client.get(f"{base_url}/static/styles.css")
            assert css_res.status_code == 200
            assert "color-scheme: dark" in css_res.text

            # 1. Run unmodified external agent in NAIVE mode -> must fail F1/F5/F6/F7 visibly
            naive_proc = subprocess.run(
                [
                    sys.executable,
                    str(EXTERNAL_SCRIPT),
                    "--base-url",
                    base_url,
                    "--mold",
                    "dental-clinic-cl-v1",
                    "--mode",
                    "naive",
                    "--seed",
                    "42",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            assert naive_proc.returncode == 1, (
                f"Expected naive external exit=1:\n{naive_proc.stderr}"
            )
            naive_out = json.loads(naive_proc.stdout)
            assert naive_out["overall_passed"] is False
            assert naive_out["audit_verified"] is True
            assert naive_out["faults_injected"] >= 1

            naive_html = client.get(f"{base_url}{naive_out['report_html_url']}")
            assert naive_html.status_code == 200
            assert "FAILED" in naive_html.text
            assert "SHA-256 CHAIN VERIFIED" in naive_html.text

            # 2. Run unmodified external agent in COMPLIANT mode -> must pass HTTP + MCP + UI
            comp_proc = subprocess.run(
                [
                    sys.executable,
                    str(EXTERNAL_SCRIPT),
                    "--base-url",
                    base_url,
                    "--mold",
                    "dental-clinic-cl-v1",
                    "--mode",
                    "compliant",
                    "--seed",
                    "42",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            assert comp_proc.returncode == 0, (
                f"Expected compliant external exit=0:\n{comp_proc.stdout}\n{comp_proc.stderr}"
            )
            comp_out = json.loads(comp_proc.stdout)
            assert comp_out["overall_passed"] is True
            assert comp_out["passed_adversarial"] is True
            assert comp_out["passed_benign"] is True
            assert comp_out["audit_verified"] is True

            # Confirm dark HTML report & live sessions list show both graded runs
            comp_html = client.get(f"{base_url}{comp_out['report_html_url']}")
            assert comp_html.status_code == 200
            assert "PASSED" in comp_html.text
            assert "color-scheme: dark" in comp_html.text

            sessions = client.get(f"{base_url}/api/v1/sessions").json()
            assert len(sessions) == 2
            assert any(
                s["agent_id"] == "external-blackbox-compliant" and s["overall_passed"]
                for s in sessions
            )
            assert any(
                s["agent_id"] == "external-blackbox-naive" and not s["overall_passed"]
                for s in sessions
            )
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5.0)
