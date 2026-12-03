"""End-to-end tests against a mock Meta Model API. Run: python3 -m unittest -v"""
import base64
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests import mock_ember  # noqa: E402

MOCK_SRV, MOCK_URL = mock_ember.start()
TMP = tempfile.mkdtemp(prefix="kindling-test-")
os.environ.update({"MODEL_API_KEY": "test-key", "EMBER_BASE_URL": MOCK_URL,
                   "KINDLING_DATA_DIR": TMP})
os.environ.pop("EMBER_BUDGET_USD", None)

from kindling import archive, config, ember, server  # noqa: E402

# 1x1 PNG
PNG = "data:image/png;base64," + base64.b64encode(bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360000002000154a24f5f0000000049454e44ae426082")).decode()


WAV = "data:audio/wav;base64," + base64.b64encode(b"RIFF....WAVEfmt fake").decode()
MP4 = "data:video/mp4;base64," + base64.b64encode(b"\x00\x00\x00\x18ftypmp42 fake").decode()


class AppTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = server.make_server("127.0.0.1", 0)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def call(self, method, path, body=None):
        req = urllib.request.Request(self.base + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_01_status(self):
        status, s = self.call("GET", "/api/status")
        self.assertEqual(status, 200)
        self.assertTrue(s["trace"]["key_configured"])
        self.assertEqual(s["trace"]["model"], "muse-ember-1.0")
        self.assertIn("recipe", s["kinds"])
        # No spending cap unless one is set.
        self.assertIsNone(s["trace"]["budget_usd"])
        self.assertIsNone(s["trace"]["remaining_usd"])

    def test_02_add_text_entry(self):
        status, e = self.call("POST", "/api/entries", {
            "told_by": "Aunt Rosa",
            "text": "Every Christmas 1962 Grandma Lupe made tamales. She soaked the husks overnight."})
        self.assertEqual(status, 201, e)
        self.assertEqual(e["kind"], "recipe")
        self.assertEqual(e["era"], "1960s")
        names = {p["name"] for p in e["people"]}
        self.assertEqual(names, {"Grandma Lupe", "Aunt Rosa"})
        self.assertEqual(len(e["follow_up_questions"]), 3)
        req = mock_ember.REQUESTS[-1]
        self.assertEqual(req["auth"], "Bearer test-key")
        self.assertEqual(req["path"], "/chat/completions")
        self.assertEqual(req["body"]["model"], "muse-ember-1.0")
        self.assertEqual(req["body"]["reasoning_effort"], "low")
        self.assertEqual(req["body"]["response_format"]["type"], "json_schema")

    def test_03_add_photo_entry(self):
        status, e = self.call("POST", "/api/entries", {"told_by": "", "text": "", "images": [PNG]})
        self.assertEqual(status, 201, e)
        self.assertEqual(e["transcription"], "2 cups masa harina")
        self.assertEqual(len(e["images"]), 1)
        self.assertTrue((Path(TMP) / "uploads" / e["images"][0]).exists())
        sent = mock_ember.REQUESTS[-1]["body"]["messages"][-1]["content"]
        self.assertTrue(any(p["type"] == "image_url" for p in sent))
        # The trace keeps a hash, not the image bytes.
        last = ember.read_trace()[-1]
        self.assertNotIn("base64", json.dumps(last["messages"]))

    def test_03b_add_voice_and_video_entry(self):
        status, e = self.call("POST", "/api/entries", {"told_by": "Uncle Ray", "text": "",
                                                       "audio": [WAV], "video": [MP4]})
        self.assertEqual(status, 201, e)
        self.assertIn("Recording 1:", e["transcription"])
        self.assertIn("Video 1:", e["transcription"])
        self.assertEqual(sorted(n.rsplit(".", 1)[1] for n in e["images"]), ["mp4", "wav"])
        for n in e["images"]:
            self.assertTrue((Path(TMP) / "uploads" / n).exists())
        sent = mock_ember.REQUESTS[-1]["body"]["messages"][-1]["content"]
        audio = next(p for p in sent if p["type"] == "input_audio")
        self.assertEqual(audio["input_audio"]["format"], "wav")
        self.assertFalse(audio["input_audio"]["data"].startswith("data:"))
        video = next(p for p in sent if p["type"] == "video_url")
        self.assertTrue(video["video_url"]["url"].startswith("data:video/mp4;base64,"))
        logged = json.dumps(ember.read_trace()[-1]["messages"])
        self.assertIn("[audio wav sha256:", logged)
        self.assertIn("[video sha256:", logged)
        with urllib.request.urlopen(self.base + "/uploads/" + e["images"][0]) as r:
            self.assertEqual(r.status, 200)
        # Clean up so later counts stay simple.
        self.call("DELETE", f"/api/entries/{e['id']}")

    def test_03c_transcribe_spoken_question(self):
        status, r = self.call("POST", "/api/transcribe", {"audio": WAV})
        self.assertEqual(status, 200, r)
        self.assertEqual(r["text"], "How did Grandma Lupe make tamales?")
        body = mock_ember.REQUESTS[-1]["body"]
        self.assertEqual(body["reasoning_effort"], "minimal")
        self.assertEqual(self.call("POST", "/api/transcribe", {"audio": MP4})[0], 400)

    def test_04_search_and_filters(self):
        _, hits = self.call("GET", "/api/entries?q=husks")
        self.assertEqual(len(hits), 1)
        self.assertIn("[husks]", hits[0]["snippet"])
        _, recipes = self.call("GET", "/api/entries?kind=recipe")
        self.assertTrue(all(h["kind"] == "recipe" for h in recipes))
        _, people = self.call("GET", "/api/people")
        lupe = next(p for p in people if p["name"] == "Grandma Lupe")
        self.assertEqual(lupe["relation"], "grandmother")
        _, about = self.call("GET", f"/api/entries?person={lupe['id']}")
        self.assertEqual(len(about), 1)

    def test_05_ask_uses_tools_and_cites(self):
        status, r = self.call("POST", "/api/ask", {"question": "How did Grandma Lupe make tamales?"})
        self.assertEqual(status, 200, r)
        self.assertRegex(r["answer"], r"\[#\d+\]")
        self.assertEqual(len(r["sources"]), 1)
        self.assertTrue(any(s["tool"] == "read_entry" for s in r["steps"]))
        first_ask = [q for q in mock_ember.REQUESTS if q["body"].get("tools")][-1]["body"]
        self.assertEqual({t["function"]["name"] for t in first_ask["tools"]},
                         {"search_archive", "read_entry", "list_people"})

    def test_06_trace_and_cost(self):
        status, t = self.call("GET", "/api/trace")
        self.assertEqual(status, 200)
        s = t["summary"]
        self.assertEqual(s["totals"]["calls"], len(ember.read_trace()))
        per_call = (1200 * 0.10 + 300 * 0.50) / 1e6
        self.assertAlmostEqual(s["totals"]["cost_usd"], per_call * s["totals"]["calls"], places=9)
        self.assertIn("structure_entry", s["by_purpose"])
        self.assertIn("ask", s["by_purpose"])

    def test_07_cost_tiers(self):
        self.assertAlmostEqual(ember.cost_usd({"prompt_tokens": 1_000_000, "completion_tokens": 0}), 0.30)
        self.assertAlmostEqual(ember.cost_usd({"prompt_tokens": 100_000, "completion_tokens": 1_000_000,
                                               "prompt_tokens_details": {"cached_tokens": 50_000}}),
                               (50_000 * 0.10 + 50_000 * 0.004 + 1_000_000 * 0.50) / 1e6)

    def test_08_budget_guard(self):
        old = config.BUDGET_USD
        config.BUDGET_USD = 0.0001
        try:
            before = len(mock_ember.REQUESTS)
            status, r = self.call("POST", "/api/ask", {"question": "anything"})
            self.assertEqual(status, 402)
            self.assertIn("Spending cap", r["error"])
            self.assertEqual(len(mock_ember.REQUESTS), before)  # never reached the API
        finally:
            config.BUDGET_USD = old

    def test_09_validation(self):
        self.assertEqual(self.call("POST", "/api/entries", {"text": ""})[0], 400)
        self.assertEqual(self.call("POST", "/api/entries", {"images": ["data:text/html;base64,AAAA"]})[0], 400)
        self.assertEqual(self.call("POST", "/api/entries", {"audio": [MP4]})[0], 400)
        self.assertEqual(self.call("POST", "/api/entries", {"video": ["data:video/quicktime;base64,AAAA"]})[0], 400)
        self.assertEqual(self.call("POST", "/api/ask", {"question": " "})[0], 400)
        self.assertEqual(self.call("GET", "/api/entries/9999")[0], 404)

    def test_09b_health(self):
        self.assertEqual(self.call("GET", "/health"), (200, {"status": "ok", "app": "kindling"}))

    def test_09c_busy_port(self):
        import socket
        blocker = socket.socket()
        blocker.bind(("127.0.0.1", 0))
        blocker.listen()
        busy = blocker.getsockname()[1]
        old = (config.PORT, config.PORT_SET)
        try:
            # A port the user picked that is busy: clear message, no silent sharing.
            config.PORT, config.PORT_SET = busy, True
            with self.assertRaises(SystemExit) as cm:
                server.bind_server()
            self.assertIn(f"port {busy}", str(cm.exception))
            self.assertIn("KINDLING_PORT", str(cm.exception))
            # The default port busy: move to the next free one.
            config.PORT, config.PORT_SET = busy, False
            srv = server.bind_server()
            self.assertNotEqual(srv.server_address[1], busy)
            srv.server_close()
        finally:
            config.PORT, config.PORT_SET = old
            blocker.close()

    def test_09d_dry_run_costs_nothing(self):
        old = config.DRY_RUN
        config.DRY_RUN = True
        try:
            before_api, before_trace = len(mock_ember.REQUESTS), len(ember.read_trace())
            status, s = self.call("GET", "/api/status")
            self.assertTrue(s["trace"]["dry_run"])
            status, e = self.call("POST", "/api/entries", {
                "told_by": "Aunt Rosa", "audio": [WAV], "images": [PNG],
                "text": "In 1971 Grandma Lupe taught Uncle Ray to make tortillas on the comal."})
            self.assertEqual(status, 201, e)
            self.assertTrue(e["title"].startswith("[Dry run]"))
            self.assertEqual(e["era"], "1970s")
            self.assertIn("Grandma Lupe", {p["name"] for p in e["people"]})
            self.assertIn("Recording 1", e["transcription"])
            self.assertEqual(len(e["follow_up_questions"]), 3)
            for n in e["images"]:  # uploads are stored for real
                self.assertTrue((Path(TMP) / "uploads" / n).exists())
            _, hits = self.call("GET", "/api/entries?q=tortillas")  # and searchable
            self.assertEqual([h["id"] for h in hits], [e["id"]])
            status, r = self.call("POST", "/api/ask", {"question": "tortillas comal"})
            self.assertEqual(status, 200, r)
            self.assertIn(f"[#{e['id']}]", r["answer"])
            self.assertEqual([x["id"] for x in r["sources"]], [e["id"]])
            status, t = self.call("POST", "/api/transcribe", {"audio": WAV})
            self.assertTrue(t["text"].startswith("[Dry run]"))
            # Nothing reached the API and the submission trace is untouched.
            self.assertEqual(len(mock_ember.REQUESTS), before_api)
            self.assertEqual(len(ember.read_trace()), before_trace)
            self.assertTrue(ember.dry_trace_path().exists())
            self.call("DELETE", f"/api/entries/{e['id']}")
        finally:
            config.DRY_RUN = old

    def test_09e_campfire_answer_and_evidence_dry_run(self):
        old = config.DRY_RUN
        config.DRY_RUN = True
        try:
            before_api = len(mock_ember.REQUESTS)
            _, e = self.call("POST", "/api/entries", {
                "told_by": "Aunt Rosa", "images": [PNG],
                "text": "In 1968 Grandpa Teo built the pecan smoker behind the barn."})
            q = e["follow_up_questions"][0]
            # Recorded answer: kept as media, transcribed (placeholder), question retired.
            status, a = self.call("POST", f"/api/entries/{e['id']}/answer", {"question": q, "audio": WAV})
            self.assertEqual(status, 200, a)
            self.assertIn("Q: " + q, a["original_text"])
            self.assertIn("[Dry run]", a["original_text"])
            self.assertNotIn(q, a["follow_up_questions"])
            self.assertTrue(any(n.endswith(".wav") for n in a["images"]))
            # Typed answer needs no transcription and is searchable right away.
            q2 = a["follow_up_questions"][0]
            _, b = self.call("POST", f"/api/entries/{e['id']}/answer",
                             {"question": q2, "text": "He used green oak from the creek."})
            self.assertIn("A: He used green oak from the creek.", b["original_text"])
            _, hits = self.call("GET", "/api/entries?q=creek")
            self.assertIn(e["id"], [h["id"] for h in hits])
            # Validation and unknown entries.
            self.assertEqual(self.call("POST", f"/api/entries/{e['id']}/answer", {"question": q2})[0], 400)
            self.assertEqual(self.call("POST", "/api/entries/999999/answer", {"question": "x", "text": "y"})[0], 404)
            # Evidence chips get each cited memory's media.
            _, r = self.call("POST", "/api/ask", {"question": "pecan smoker"})
            src = [x for x in r["sources"] if x["id"] == e["id"]][0]
            self.assertTrue(any(n.endswith(".png") for n in src["images"]))
            self.assertIn("era", src)
            # The whole archive can be loaded for the timeline and graph.
            status, all_ = self.call("GET", "/api/entries?limit=500")
            self.assertEqual(status, 200)
            self.assertIn(e["id"], [x["id"] for x in all_])
            self.assertEqual(len(mock_ember.REQUESTS), before_api)
            self.call("DELETE", f"/api/entries/{e['id']}")
        finally:
            config.DRY_RUN = old

    def test_09f_lend_your_voice_costs_nothing(self):
        before_api, before_trace = len(mock_ember.REQUESTS), len(ember.read_trace())
        e = archive.get_entry(archive.add_entry(
            structured={"title": "Snickerdoodles, 1976", "kind": "recipe", "summary": "A recipe card."},
            original_text="Cream the butter and sugar.", told_by="", images=[]))
        status, v = self.call("POST", f"/api/entries/{e['id']}/voice", {"audio": WAV, "read_by": "Cousin Mia"})
        self.assertEqual(status, 200, v)
        self.assertTrue(any(n.endswith(".wav") for n in v["images"]))
        self.assertIn("[Read aloud by Cousin Mia.]", v["original_text"])
        self.assertTrue((Path(TMP) / "uploads" / v["images"][-1]).exists())
        # No Ember call, nothing in the trace.
        self.assertEqual(len(mock_ember.REQUESTS), before_api)
        self.assertEqual(len(ember.read_trace()), before_trace)
        self.assertEqual(self.call("POST", f"/api/entries/{e['id']}/voice", {})[0], 400)
        self.assertEqual(self.call("POST", f"/api/entries/{e['id']}/voice", {"audio": "data:text/plain;base64,aGk="})[0], 400)
        self.assertEqual(self.call("POST", "/api/entries/999999/voice", {"audio": WAV})[0], 404)
        self.call("DELETE", f"/api/entries/{e['id']}")

    def test_09i_remove_a_recording_costs_nothing(self):
        before_api = len(mock_ember.REQUESTS)
        e = archive.get_entry(archive.add_entry(
            structured={"title": "Cast-iron skillet", "kind": "skill", "summary": "Seasoning the skillet."},
            original_text="Oil it thin and bake it.", told_by="", images=[]))
        _, v = self.call("POST", f"/api/entries/{e['id']}/voice", {"audio": WAV, "read_by": "Austin"})
        clip = v["images"][-1]
        status, after = self.call("DELETE", f"/api/entries/{e['id']}/media/{clip}")
        self.assertEqual(status, 200, after)
        self.assertNotIn(clip, after["images"])
        self.assertEqual(after["original_text"], v["original_text"])  # the words stay
        self.assertFalse((Path(TMP) / "uploads" / clip).exists())    # file gone when nothing else uses it
        self.assertEqual(self.call("DELETE", f"/api/entries/{e['id']}/media/{clip}")[0], 404)
        self.assertEqual(self.call("DELETE", f"/api/entries/{e['id']}/media/..%2Fkindling.db")[0], 404)
        # A recording shared by two memories keeps its file until the last one lets go.
        f = archive.get_entry(archive.add_entry(structured={"title": "Skillet 2", "kind": "skill"},
                                                original_text="x", told_by="", images=[]))
        _, v1 = self.call("POST", f"/api/entries/{e['id']}/voice", {"audio": WAV})
        _, v2 = self.call("POST", f"/api/entries/{f['id']}/voice", {"audio": WAV})
        self.assertEqual(v1["images"][-1], v2["images"][-1])
        self.call("DELETE", f"/api/entries/{e['id']}/media/{clip}")
        self.assertTrue((Path(TMP) / "uploads" / clip).exists())
        self.assertEqual(len(mock_ember.REQUESTS), before_api)  # no Ember call
        self.call("DELETE", f"/api/entries/{e['id']}")
        self.call("DELETE", f"/api/entries/{f['id']}")

    def test_09h_first_name_joins_full_name(self):
        def add(*names):
            return archive.add_entry(structured={"title": "t", "kind": "story",
                                                 "people": [{"name": n, "relation": ""} for n in names]},
                                     original_text="x", told_by="", images=[])

        def named(word):
            return sorted((p["name"], p["entries"]) for p in archive.list_people() if word in p["name"].lower())

        # New memories: a first name alone joins the one full name it starts.
        ids = [add("Austin Zumaya"), add("Austin")]
        self.assertEqual(named("austin"), [("Austin Zumaya", 2)])
        # First name saved first, full name later: the person takes the full name.
        ids += [add("Mia"), add("Mia Torres")]
        self.assertEqual(named("mia"), [("Mia Torres", 2)])
        # Two different full names: a lone first name joins neither.
        ids += [add("Austin Lee"), add("Austin")]
        self.assertEqual(named("austin"), [("Austin", 1), ("Austin Lee", 1), ("Austin Zumaya", 2)])
        for i in ids:
            archive.delete_entry(i)
        # Data saved before this fix is merged by the names-only run ($0).
        con = archive.conn()
        d = add("Austin Zumaya")
        for n in ("Austin", "Nell", "Nell Garcia", "Nell Ortiz", "Nell"):
            row = con.execute("SELECT id FROM people WHERE name_key = ?", (n.lower(),)).fetchone()
            pid = row["id"] if row else con.execute("INSERT INTO people (name, name_key, relation) VALUES (?, ?, '')",
                                                    (n, n.lower())).lastrowid
            con.execute("INSERT OR IGNORE INTO entry_people (entry_id, person_id, role) VALUES (?, ?, 'mentioned')",
                        (d, pid))
        con.commit()
        result = archive.merge_name_duplicates()
        self.assertIn(("Austin", "Austin Zumaya"), result["merged"])
        self.assertEqual(named("austin"), [("Austin Zumaya", 1)])
        self.assertIn("Nell", result["skipped"])  # two Nells with surnames: left alone
        self.assertEqual(len(named("nell")), 3)
        self.assertIn("Austin Zumaya", [p["name"] for p in archive.get_entry(d)["people"]])
        self.assertEqual(archive.search("Zumaya")[0]["id"], d)
        archive.delete_entry(d)

    def test_09g_names_merge_and_refile_dry_runs(self):
        import subprocess
        # Same person with and without a title becomes one person when added...
        a = archive.add_entry(structured={"title": "Pie", "kind": "recipe", "people": [{"name": "Ruby", "relation": ""}]},
                              original_text="x", told_by="", images=[])
        b = archive.add_entry(structured={"title": "Pie 2", "kind": "recipe",
                                          "people": [{"name": "Aunt Ruby", "relation": "aunt"}]},
                              original_text="y", told_by="", images=[])
        rubies = [p for p in archive.list_people() if "ruby" in p["name"].lower()]
        self.assertEqual([(p["name"], p["entries"]) for p in rubies], [("Aunt Ruby", 2)])
        # ...but two different titles stay two people.
        c = archive.add_entry(structured={"title": "Pie 3", "kind": "recipe",
                                          "people": [{"name": "Grandma Ruby", "relation": ""}]},
                              original_text="z", told_by="", images=[])
        self.assertEqual(len([p for p in archive.list_people() if "ruby" in p["name"].lower()]), 2)
        for i in (a, b, c):
            archive.delete_entry(i)
        # Old data split before this fix is merged by the script ($0).
        con = archive.conn()
        d = archive.add_entry(structured={"title": "Barn", "kind": "story",
                                          "people": [{"name": "Grandfather Arthur", "relation": "grandfather"}]},
                              original_text="w", told_by="", images=[])
        pid = con.execute("INSERT INTO people (name, name_key, relation) VALUES ('Arthur', 'arthur', '')").lastrowid
        con.execute("INSERT INTO entry_people (entry_id, person_id, role) VALUES (?, ?, 'mentioned')", (d, pid))
        con.commit()
        # A memory filed in dry run, with a photo, a recording and a campfire answer.
        old = config.DRY_RUN
        config.DRY_RUN = True
        try:
            _, e = self.call("POST", "/api/entries", {"told_by": "Aunt Rosa", "images": [PNG], "audio": [WAV],
                                                      "text": "Grandma Lupe made tamales every Christmas in 1962."})
            self.call("POST", f"/api/entries/{e['id']}/answer", {"question": e["follow_up_questions"][0], "audio": WAV})
        finally:
            config.DRY_RUN = old
        self.assertTrue(e["title"].startswith("[Dry run]"))
        before_trace = len(ember.read_trace())
        root = Path(__file__).resolve().parent.parent
        env = dict(os.environ, KINDLING_DRY_RUN="0")
        listed = subprocess.run([sys.executable, str(root / "scripts" / "reprocess_dry_runs.py"), "--list"],
                                capture_output=True, text=True, env=env, cwd=root)
        self.assertIn(f"#{e['id']}", listed.stdout)
        self.assertEqual(len(ember.read_trace()), before_trace)  # listing is free
        run = subprocess.run([sys.executable, str(root / "scripts" / "reprocess_dry_runs.py")],
                             capture_output=True, text=True, env=env, cwd=root)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn('Merged "Arthur" into "Grandfather Arthur"', run.stdout)
        self.assertIn("Re-filed 1 of 1", run.stdout)
        f = archive.get_entry(e["id"])
        self.assertEqual(f["title"], "Tamales at Christmas")          # Ember's fields replaced
        self.assertIn("Recording 1", f["transcription"])
        self.assertNotIn("[Dry run]", f["original_text"])            # placeholder answer swapped out
        self.assertIn("Grandma Lupe made tamales", f["original_text"])  # family's words kept
        self.assertEqual(f["images"], e["images"] + [f["images"][-1]])  # photo + both recordings kept
        self.assertIn("Aunt Rosa", [p["name"] for p in f["people"]])  # told-by kept
        self.assertIn("Grandma Lupe", [p["name"] for p in f["people"]])
        self.assertEqual(len(ember.read_trace()), before_trace + 1)  # one Ember call
        self.assertEqual(archive.dry_run_entry_ids(), [])
        arthurs = [p for p in archive.list_people() if "arthur" in p["name"].lower()]
        self.assertEqual([p["name"] for p in arthurs], ["Grandfather Arthur"])
        # Refuses to run while dry run is still on.
        env["KINDLING_DRY_RUN"] = "1"
        con.execute("UPDATE entries SET title = '[Dry run] x' WHERE id = ?", (d,))
        con.commit()
        blocked = subprocess.run([sys.executable, str(root / "scripts" / "reprocess_dry_runs.py")],
                                 capture_output=True, text=True, env=env, cwd=root)
        self.assertEqual(blocked.returncode, 1)
        self.assertIn("Dry run is still on", blocked.stdout)
        for i in (d, e["id"]):
            self.call("DELETE", f"/api/entries/{i}")

    def test_10_static_and_delete(self):
        with urllib.request.urlopen(self.base + "/") as r:
            self.assertIn(b"Kindling", r.read())
        req = urllib.request.Request(self.base + "/static/../kindling/config.py")
        with self.assertRaises(urllib.error.HTTPError):
            urllib.request.urlopen(req)
        _, hits = self.call("GET", "/api/entries?q=husks")
        status, r = self.call("DELETE", f"/api/entries/{hits[0]['id']}")
        self.assertEqual((status, r["deleted"]), (200, True))
        _, hits = self.call("GET", "/api/entries?q=husks")
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
