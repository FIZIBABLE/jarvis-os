"""Comprehensive automated tests for standalone J.A.R.V.I.S. v2."""

from __future__ import annotations

import base64
import json
import re
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import BASE_DIR, DEFAULT_CONFIG, redact_config, save_config
from engine import detect_instant_reflex, discover_skills, execute_tool, infer_fallback_calls, list_skills_info
from server import JarvisApp, create_server
from voice import clean_speech_text


class JarvisV2Tests(unittest.TestCase):
    def test_skills_discovery_reflexes_and_math(self) -> None:
        plugins = discover_skills(force_reload=True)
        for req in ("show_weather", "show_visuals", "start_timer", "convert_or_calculate", "launch_pc_action", "show_pc_telemetry"):
            self.assertIn(req, plugins)

        names = {s["name"] for s in list_skills_info()}
        self.assertTrue({"show_chart", "search_web_card", "show_briefing_card", "show_weather", "show_visuals", "start_timer", "convert_or_calculate"}.issubset(names))

        # Instant zero-latency reflexes
        rx_clear = detect_instant_reflex("Ukliď to prosím")
        assert rx_clear is not None
        self.assertEqual(rx_clear[0]["name"], "manage_canvas")
        self.assertEqual(rx_clear[0]["arguments"]["action"], "clear")

        rx_time = detect_instant_reflex("Kolik je hodin?")
        assert rx_time is not None
        self.assertEqual(rx_time[0]["name"], "instant_time")

        rx_timer = detect_instant_reflex("Nastav časovač na 5 minut")
        assert rx_timer is not None
        self.assertEqual(rx_timer[0]["name"], "start_timer")
        self.assertEqual(rx_timer[0]["arguments"]["seconds"], 300)

        rx_pomo = detect_instant_reflex("Spusť pomodoro")
        assert rx_pomo is not None
        self.assertEqual(rx_pomo[0]["arguments"]["seconds"], 1500)

        rx_yt = detect_instant_reflex("Jarvisi, otevři YouTube")
        assert rx_yt is not None
        self.assertEqual(rx_yt[0]["name"], "launch_pc_action")
        self.assertEqual(rx_yt[0]["arguments"]["target"], "youtube")

        # Math calculator skill
        mres = execute_tool(DEFAULT_CONFIG, "convert_or_calculate", {"mode": "math", "expression": "4500 * 0.18", "label": "DPH"})
        self.assertTrue(mres["ok"])
        self.assertEqual(mres["card"]["type"], "kpi")
        self.assertEqual(mres["card"]["data"]["big"], "810")

        # Timer skill
        tres = execute_tool(DEFAULT_CONFIG, "start_timer", {"seconds": 90, "label": "Čaj"})
        self.assertTrue(tres["ok"])
        self.assertEqual(tres["card"]["type"], "timer")
        self.assertEqual(tres["card"]["data"]["total_seconds"], 90)

        # Fallback intents
        self.assertEqual(infer_fallback_calls("Jaké je počasí v Brně?")[0]["name"], "show_weather")
        self.assertEqual(infer_fallback_calls("Ukaž mi fotky Porsche 911")[0]["name"], "show_visuals")
        cur_calls = infer_fallback_calls("Kolik je 250 dolarů v korunách?")
        self.assertEqual(cur_calls[0]["name"], "convert_or_calculate")
        self.assertEqual(cur_calls[0]["arguments"]["from_currency"], "USD")
        self.assertEqual(cur_calls[0]["arguments"]["to_currency"], "CZK")

        # Pronunciation cleaner & visual lookup router
        from engine import detect_visual_lookup_calls

        self.assertIsNotNone(detect_visual_lookup_calls("Kdo je FattyPillow?"))
        self.assertIsNone(detect_visual_lookup_calls("najdi streamera co se jmenuje v angličtině tlustý polštář"))

        spoken = clean_speech_text("RTX 5090 má 42°C a vítr 18 km/h, 100% výkon, 250 USD.")
        self.assertIn("RTX 5090", spoken)
        self.assertIn("stupňů Celsia", spoken)
        self.assertIn("kilometrů za hodinu", spoken)
        self.assertIn("procent", spoken)
        self.assertIn("dolarů", spoken)

    def test_frontend_dom_ids_and_brace_integrity(self) -> None:
        html = (BASE_DIR / "static" / "index.html").read_text(encoding="utf-8")
        js = (BASE_DIR / "static" / "app.js").read_text(encoding="utf-8")
        orb = (BASE_DIR / "static" / "orb_webgl.js").read_text(encoding="utf-8")
        css = (BASE_DIR / "static" / "styles.css").read_text(encoding="utf-8")

        # Verify every getElementById referenced in app.js exists in index.html
        ids_in_html = set(re.findall(r'id="([^"]+)"', html))
        ids_in_js = set(re.findall(r'getElementById\("([^"]+)"\)', js))
        missing = ids_in_js - ids_in_html
        self.assertEqual(missing, set(), f"Missing HTML IDs referenced in app.js: {missing}")

        # Basic balanced braces check across JS and CSS
        for name, src in (("app.js", js), ("orb_webgl.js", orb), ("styles.css", css)):
            self.assertEqual(src.count("{"), src.count("}"), f"Unbalanced braces in {name}")

    def test_config_redaction_and_live_http_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            state_path = Path(tmp) / "state.json"
            cfg = json.loads(json.dumps(DEFAULT_CONFIG))
            cfg["ollama"]["enabled"] = False
            cfg["voice"]["elevenlabs_api_key"] = "sk_secret_9876"
            cfg["remote"]["telegram_bot_token"] = "123456:TG_SECRET_4321"
            save_config(cfg, cfg_path)

            redacted = redact_config(cfg)
            self.assertEqual(redacted["voice"]["elevenlabs_api_key"], "••••9876")
            self.assertTrue(redacted["voice"]["has_elevenlabs_api_key"])
            self.assertEqual(redacted["remote"]["telegram_bot_token"], "••••4321")
            self.assertTrue(redacted["remote"]["has_telegram_bot_token"])

            app = JarvisApp(config_path=cfg_path, state_path=state_path)
            srv = create_server("127.0.0.1", 0, app=app)
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                base = f"http://127.0.0.1:{port}"
                op = urllib.request.build_opener(urllib.request.ProxyHandler({}))

                for asset in ("/", "/mobile", "/manifest.json", "/static/app.js", "/static/orb_webgl.js", "/static/styles.css"):
                    with op.open(f"{base}{asset}") as r:
                        self.assertEqual(r.status, 200)

                # Config endpoint never leaks full secret key
                with op.open(f"{base}/api/status") as r:
                    st = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(st["config"]["voice"]["elevenlabs_api_key"], "••••9876")

                # Instant timer SSE reflex
                treq = urllib.request.Request(
                    f"{base}/api/command",
                    data=json.dumps({"command": "Nastav časovač na 3 minuty"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with op.open(treq) as r:
                    sse = r.read().decode("utf-8")
                    self.assertIn("event: card", sse)
                    self.assertIn("card_timer_", sse)
                    self.assertIn("event: speak_chunk", sse)

                # Reset history endpoint
                rreq = urllib.request.Request(f"{base}/api/history/reset", data=b"{}", headers={"Content-Type": "application/json"}, method="POST")
                with op.open(rreq) as r:
                    self.assertTrue(json.loads(r.read().decode("utf-8"))["ok"])

                # New Remote/Torvis endpoints
                for ep in ("/api/jobs", "/api/approvals", "/api/memory", "/api/calls"):
                    with op.open(f"{base}{ep}") as r:
                        self.assertEqual(r.status, 200)

                # Persona switch via reflex SSE
                preq = urllib.request.Request(
                    f"{base}/api/command",
                    data=json.dumps({"command": "Přepni na Ultrona"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with op.open(preq) as r:
                    psse = r.read().decode("utf-8")
                    self.assertIn("event: persona_change", psse)
                    self.assertIn("ultron", psse)

                # Reset back to jarvis persona
                jreq = urllib.request.Request(
                    f"{base}/api/persona",
                    data=json.dumps({"persona": "jarvis"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with op.open(jreq) as r:
                    self.assertEqual(json.loads(r.read().decode("utf-8"))["persona"], "jarvis")

                # Media upload endpoint
                tiny_png = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16).decode("ascii")
                ureq = urllib.request.Request(
                    f"{base}/api/media/upload",
                    data=json.dumps({"name": "test_drop.png", "data_url": f"data:image/png;base64,{tiny_png}"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with op.open(ureq) as r:
                    ures = json.loads(r.read().decode("utf-8"))
                    self.assertTrue(ures["ok"])
                    self.assertEqual(ures["url"], "/api/media/test_drop.png")
                # Clean up uploaded test file
                test_file = BASE_DIR / "data" / "media" / "test_drop.png"
                if test_file.is_file():
                    test_file.unlink()
            finally:
                srv.shutdown()
                srv.server_close()

    def test_memory_approvals_jobs_and_steam_parser(self) -> None:
        from approvals import create_approval, decide_approval, list_pending_approvals
        from jobs import get_job, start_background_job
        from memory import add_memory_fact, format_memory_prompt, load_memory, remove_memory_fact, set_persona
        from skills.software_installer import parse_steam_acf

        with tempfile.TemporaryDirectory() as tmp:
            mpath = Path(tmp) / "memory.json"
            item = add_memory_fact("Uživatel má RTX 5090", category="pc", path=mpath)
            self.assertIn("RTX 5090", format_memory_prompt(mpath))
            self.assertEqual(set_persona("ultron", mpath), "ultron")
            self.assertEqual(load_memory(mpath)["persona"], "ultron")
            self.assertEqual(remove_memory_fact(item["id"], mpath), 1)
            self.assertEqual(format_memory_prompt(mpath), "")

            # Steam ACF parser test
            acf = Path(tmp) / "appmanifest_730.acf"
            acf.write_text(
                '"AppState"\n{\n\t"appid"\t\t"730"\n\t"name"\t\t"Counter-Strike 2"\n\t"StateFlags"\t\t"1026"\n\t"BytesToDownload"\t\t"1000000"\n\t"BytesDownloaded"\t\t"450000"\n\t"SizeOnDisk"\t\t"32212254720"\n}\n',
                encoding="utf-8",
            )
            parsed = parse_steam_acf(acf)
            self.assertIsNotNone(parsed)
            self.assertEqual(parsed["name"], "Counter-Strike 2")
            self.assertTrue(parsed["updating"])
            self.assertEqual(parsed["percent"], 45.0)

        # Approval Gate: approve & execute vs reject
        ran = []
        a1 = create_approval(title="Test Install", description="Install 7zip", action_type="install_app", payload={}, executor=lambda: (ran.append(1) or {"ok": True, "summary": "Installed!"}))
        self.assertTrue(any(p["id"] == a1["id"] for p in list_pending_approvals()))
        dec1 = decide_approval(a1["id"], True, source="test")
        self.assertTrue(dec1["ok"])
        self.assertEqual(ran, [1])

        a2 = create_approval(title="Test Reject", description="No", action_type="delete", payload={}, executor=lambda: (ran.append(2) or {"ok": True}))
        dec2 = decide_approval(a2["id"], False, source="test")
        self.assertTrue(dec2["ok"])
        self.assertEqual(ran, [1])

        # Background Job execution
        done_ev = threading.Event()

        def _worker(report, cancel_ev):
            report(50, "Polovina hotova")
            done_ev.set()
            return {"ok": True, "summary": "Test úkol dokončen."}

        job = start_background_job(title="Unit Test Job", kind="test", worker=_worker, notify_on_done=False, call_on_done=False)
        self.assertTrue(done_ev.wait(timeout=3.0))
        time.sleep(0.05)
        cur = get_job(job["id"])
        self.assertEqual(cur["status"], "done")
        self.assertEqual(cur["progress"], 100)


if __name__ == "__main__":
    unittest.main()
