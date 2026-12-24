"""Incremental library updates: offline, isolated, no user profile or image writes."""
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest import mock

from tools import card_library_index as library
from tools import update_card_library as update
from tools import shinycolorsdb_import as imp
from agent.core import team_recommend


CARD = {"enzaId": "2040060210", "cardUuid": "66666666-7777-8888-9999-aaaaaaaaaaaa",
        "cardType": "S_SSR", "cardHash": "h1", "cardName": "Example", "panelSPOffset": 0,
        "idol": {"idolName": "Example"}}


class CardLibraryUpdateTest(unittest.TestCase):
    def setUp(self):
        imp.PRIVATE_ROOT.mkdir(parents=True, exist_ok=True)   # absent in a fresh clone
        self.temp = tempfile.TemporaryDirectory(dir=imp.PRIVATE_ROOT)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        update.write_json(self.root / "index.json", [CARD])
        self.index = imp.load_index([self.root / "index.json"])
        # refresh_icons also fetches the pinned item icons: no network here, and an existing manifest
        from tools import ui_game_assets_fetch as fetch
        from tools import ui_game_assets as assets
        self.items = []
        for target, name, value in ((fetch, "fetch_enza", lambda *_a, **_k: list(self.items)),
                                    (fetch, "fetch_tiles", lambda *_a, **_k: []),
                                    (assets, "OUT_DIR", self.root / "game-assets")):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        (self.root / "game-assets").mkdir()
        (self.root / "game-assets" / "manifest.json").write_text("{}", encoding="utf-8")

    def client(self, card=CARD):
        responses = [(200, {}, b""), (200, {"Content-Type": "application/json"}, json.dumps(card).encode())]
        return imp.Importer(self.root, transport=lambda *_: responses.pop(0), sleep=lambda _: None,
                            clock=lambda: 0)

    def test_unchanged_does_not_fetch_convert_or_create_snapshot(self):
        report = update.update_plan(self.index, {CARD["enzaId"]: {"card_hash": "h1", "card_uuid": CARD["cardUuid"]}})
        client = mock.Mock()
        with mock.patch.object(update.converter, "convert_snapshot", side_effect=AssertionError("conversion")):
            result = update.apply_update(self.root, self.index, report, client)
        self.assertEqual(result["status"], "unchanged")
        self.assertFalse(result["rebuilt"])
        self.assertFalse(client.fetch.called)
        self.assertFalse(list(self.root.glob("snapshot-*")))

    def test_new_card_published_and_personal_files_unchanged(self):
        profile = self.root / "user-profile.json"
        profile.write_bytes(b'{"owned":{"2040060210":{"level":63,"limit_break":2}},"books":[1]}')
        before = profile.read_bytes()
        report = update.update_plan(self.index, {})
        result = update.apply_update(self.root, self.index, report, self.client(), wiki_cards=[])
        folder = self.root / result["snapshot"]
        self.assertTrue((folder / "merged-update.json").is_file())
        self.assertEqual(update.cached_cards(self.root)[CARD["enzaId"]]["card_hash"], "h1")
        self.assertEqual(profile.read_bytes(), before)
        self.assertEqual(result["updated_cards"], 1)
        self.assertEqual(update.update_plan(self.index, update.cached_cards(self.root))["pending"], [])

    def test_version_ignores_index_file_location_but_tracks_hash(self):
        old = update.update_plan(self.index, {})["source_version"]
        changed = {key: {**row, "index_file": "different", "card_hash": "new"} for key, row in self.index.items()}
        self.assertNotEqual(old, update.update_plan(changed, {})["source_version"])
        changed[CARD["enzaId"]]["card_hash"] = "h1"
        self.assertEqual(old, update.update_plan(changed, {})["source_version"])

    def test_hash_mismatch_never_activates_snapshot(self):
        report = update.update_plan(self.index, {})
        with self.assertRaises(imp.ImportRefused):
            update.apply_update(self.root, self.index, report, self.client({**CARD, "cardHash": "drift"}), wiki_cards=[])
        self.assertFalse(list(self.root.glob("snapshot-*")))
        self.assertEqual(update.cached_cards(self.root), {})

    def test_new_merged_card_outranks_old_merged_recommendation(self):
        old = self.root / "snapshot-old"
        old.mkdir()
        update.write_json(old / "manifest.json", {"generated_at": "2020-01-01", "entries": []})
        raw = update.converter.convert_card({**CARD, "cardName": "Old"})
        update.write_json(old / "merged-old.json", {"cards": [raw]})
        result = update.apply_update(self.root, self.index, update.update_plan(self.index, {}), self.client(), wiki_cards=[])
        library = team_recommend.load_library(self.root, legacy=(), id_map=mock.Mock())
        self.assertEqual(library["cards"][CARD["enzaId"]]["name"], "Example")
        self.assertEqual(library["sources"][CARD["enzaId"]], "merged:" + result["snapshot"])

    def test_one_batch_limit_leaves_remaining_cards(self):
        index = {**self.index, "2040060220": {**self.index[CARD["enzaId"]], "card_hash": "h2"}}
        report = update.update_plan(index, {})
        result = update.apply_update(self.root, index, report, self.client(), max_cards=1, wiki_cards=[])
        self.assertEqual(result["remaining_cards"], 1)
        self.assertEqual(update.update_plan(index, update.cached_cards(self.root))["pending"], ["2040060220"])

    def catalog_client(self, count, *, fail_after=None, cards=None, on_detail=None, recent=None):
        cards = cards if cards is not None else [{**CARD, "enzaId": str(2040060000 + i),
                  "cardUuid": f"66666666-7777-8888-9999-{i:012x}"} for i in range(count)]
        by_uuid = {card["cardUuid"]: card for card in cards}
        calls = []
        details = []
        def transport(url, _headers):
            calls.append(url)
            if url.endswith("/robots.txt"):
                return 200, {}, b""
            if url.endswith("/recentUpdate"):
                payload = cards[-12:] if recent is None else recent
            elif url.endswith("/idolList"):
                payload = [{"idolId": 1}]
            elif "/idolInfo?" in url:
                idol_id = int(url.split("=")[-1])
                payload = {"cardLists": [row for row in cards if row.get("idolId", 1) == idol_id]}
            else:
                if fail_after is not None and len(details) >= fail_after:
                    raise OSError("offline fixture: detail unavailable")
                payload = by_uuid[url.split("=")[-1]]
                details.append(payload["enzaId"])
                if on_detail is not None:
                    on_detail(details)
            return 200, {"Content-Type": "application/json"}, json.dumps(payload).encode()
        client = imp.Importer(self.root, transport=transport, sleep=lambda _: None, clock=lambda: 0)
        return client, calls, details

    def seed_catalog(self):
        cards = [{**CARD, "enzaId": str(2040060000 + i), "idolId": 1, "releaseDate": "2026-12-20",
                  "cardUuid": f"66666666-7777-8888-9999-{i:012x}"} for i in range(13)]
        client, _, _ = self.catalog_client(13, cards=cards)
        with mock.patch.object(update, "cached_wiki_cards", return_value=[]):
            result = update.run_update(self.root, client=client, all_cards=True)
        self.assertTrue(result["complete"])
        update.write_json(self.root / "last-update.json", result)
        return cards, result

    def test_recent_check_reuses_old_library_without_periodic_refresh_and_repairs_missing_detail(self):
        cards, first = self.seed_catalog()
        first["checked_at"] = first["full_checked_at"] = "2020-01-01T00:00:00+00:00"
        update.write_json(self.root / "last-update.json", first)
        client, calls, details = self.catalog_client(13, cards=cards)
        with mock.patch.object(update, "installed_images", return_value=({row["enzaId"] for row in cards}, True)), \
             mock.patch.object(update, "refresh_icons", side_effect=AssertionError("image request")):
            result = update.run_update(self.root, client=client, with_icons=True)
        self.assertEqual(result["catalog_check"], "recent")
        self.assertNotIn("full_checked_at", result)
        self.assertTrue(result["icons"]["reused"])
        self.assertEqual(result["status"], "unchanged")
        self.assertEqual([url.split("/")[-1] for url in calls], ["robots.txt", "recentUpdate"])
        self.assertFalse(details)
        entry = update.cached_cards(self.root)[cards[0]["enzaId"]]
        (self.root / first["snapshots"][0] / entry["file"]).write_bytes(b"broken")
        with mock.patch.object(update, "cached_wiki_cards", return_value=[]):
            repaired = update.run_update(self.root, client=client)
        self.assertEqual(repaired["updated_cards"], 1)
        self.assertEqual(details, [cards[0]["enzaId"]])

    def test_verified_files_are_not_read_again_until_they_change(self):
        cards, first = self.seed_catalog()
        update.cached_cards(self.root)
        stats = {}
        with mock.patch.object(update, "file_sha256", side_effect=AssertionError("hashed again")):
            self.assertEqual(len(update.cached_cards(self.root, stats)), 13)
        self.assertEqual((stats["done"], stats["total"], stats["hashed"]), (13, 13, 0))
        entry = update.cached_cards(self.root)[cards[0]["enzaId"]]
        path = self.root / first["snapshots"][0] / entry["file"]
        body = path.read_bytes()
        path.write_bytes(b"x" * len(body))   # same size: the write time still gives it away
        stamp = path.stat().st_mtime_ns + 1_000_000_000
        update.os.utime(path, ns=(stamp, stamp))
        stats = {}
        self.assertNotIn(cards[0]["enzaId"], update.cached_cards(self.root, stats))
        self.assertEqual(stats["hashed"], 1)
        path.write_bytes(body)
        self.assertEqual(len(update.cached_cards(self.root)), 13)
        (self.root / library.INDEX_NAME).write_text("broken", encoding="utf-8")
        self.assertEqual(len(update.cached_cards(self.root, stats)), 13)
        self.assertEqual(stats["hashed"], 13)

    def test_drifted_new_file_falls_back_to_the_older_snapshot(self):
        cards, first = self.seed_catalog()
        old = self.root / first["snapshots"][0]
        new = self.root / "snapshot-99991231-update"
        update.shutil.copytree(old, new)
        manifest = json.loads((new / "manifest.json").read_text(encoding="utf-8"))
        manifest["generated_at"] = "9999-12-31T00:00:00+00:00"
        update.write_json(new / "manifest.json", manifest)
        (new / manifest["entries"][0]["file"]).write_bytes(b"broken")
        for _ in range(2):   # hashed, then from the verified list
            self.assertEqual(len(update.cached_cards(self.root)), 13)
        keys = library.file_stamps(library.load(self.root))
        self.assertEqual(sum(key.startswith(old.name) for key in keys), 1)

    def check_then_client(self, cards, **kwargs):
        """The host's order: the start-up check in one process, the user's update in the next."""
        client, _, _ = self.catalog_client(0, cards=cards)
        client.cache_dir = self.root / "index-cache"
        with mock.patch.object(update, "installed_images", return_value=({c["enzaId"] for c in cards}, True)):
            found = update.check_updates(self.root, client)
        client, calls, details = self.catalog_client(0, cards=cards, **kwargs)
        client.cache_dir = self.root / "index-cache"
        return found, client, calls, details

    def run_default_client(self, client, **kwargs):
        with mock.patch.object(update, "cached_wiki_cards", return_value=[]), \
             mock.patch.object(imp, "Importer", return_value=client):
            return update.run_update(self.root, all_cards=True, **kwargs)

    def test_update_after_the_startup_check_goes_straight_to_the_new_card(self):
        cards, _ = self.seed_catalog()
        cards.append({**cards[-1], "enzaId": "2040060020", "cardUuid": CARD["cardUuid"]})
        found, client, calls, details = self.check_then_client(cards)
        self.assertEqual(found["todo"], {"new": 1, "changed": 0, "details": 0, "icons": 0})
        self.assertEqual(library.load(self.root)["todo"]["new"], ["2040060020"])
        result = self.run_default_client(client)
        self.assertEqual((result["catalog_check"], result["check_reused"], details), ("targeted", True, ["2040060020"]))
        self.assertEqual(len(calls), 1)   # the card itself: no robots.txt, feed or directory again
        self.assertEqual(result["todo"]["new"], 0)
        data = library.load(self.root)
        self.assertEqual((data["todo"]["new"], data["todo"]["details"]), ([], []))
        self.assertTrue(data["cards"]["2040060020"]["file"].endswith("/s-2040060020-h1.json"))
        # nothing left to do: the next update asks the source again
        client, calls, _ = self.catalog_client(0, cards=cards)
        client.cache_dir = self.root / "index-cache"
        again = self.run_default_client(client)
        self.assertEqual((again["status"], again["check_reused"]), ("unchanged", False))
        self.assertEqual([url.split("/")[-1] for url in calls], ["recentUpdate"])   # robots.txt is remembered

    def test_old_or_damaged_startup_check_is_not_reused(self):
        cards, _ = self.seed_catalog()
        cards.append({**cards[-1], "enzaId": "2040060020", "cardUuid": CARD["cardUuid"]})
        for age in ("2020-01-01T00:00:00+00:00", "9999-01-01T00:00:00+00:00", "bad", None):
            with self.subTest(at=age):
                data = library.load(self.root)
                data.update(todo={"new": ["2040060020"]}, check={"at": age})
                self.assertFalse(library.planned_recently(data, update.REUSE_CHECK_SECONDS))
        _, client, calls, details = self.check_then_client(cards)
        (self.root / library.INDEX_NAME).write_text('{"version": 1, "cards": []}', encoding="utf-8")
        result = self.run_default_client(client)
        self.assertFalse(result["check_reused"])
        self.assertEqual([url.split("/")[-1].split("?")[0] for url in calls], ["recentUpdate", "idolInfo", "sCardInfo"])
        self.assertEqual(len(library.load(self.root)["cards"]), 14)

    def test_remembered_lists_that_disagree_are_asked_again(self):
        cards, _ = self.seed_catalog()
        cards.append({**cards[-1], "enzaId": "2040060020", "cardUuid": CARD["cardUuid"]})
        _, client, calls, details = self.check_then_client(cards)
        for meta in (self.root / "index-cache").glob("*.meta.json"):
            payload = json.loads(meta.read_text(encoding="utf-8"))
            if "idolInfo" in payload["url"]:   # an older directory without the new card
                body = json.dumps({"cardLists": cards[:-1]}).encode()
                meta.with_name(meta.name.replace(".meta", "")).write_bytes(body)
                update.write_json(meta, {**payload, "sha256": update.sha256(body).hexdigest()})
        result = self.run_default_client(client)
        self.assertEqual((result["status"], details), ("updated", ["2040060020"]))
        self.assertEqual(sum("idolInfo" in url for url in calls), 1)

    def test_picture_the_host_does_not_have_no_longer_slows_every_update(self):
        cards, _ = self.seed_catalog()
        gone, ids = cards[0]["enzaId"], {row["enzaId"] for row in cards}
        client, _, _ = self.catalog_client(13, cards=cards)
        with mock.patch.object(update, "installed_images", return_value=(ids - {gone}, True)), \
             mock.patch.object(update, "refresh_icons", return_value={"cards": 13, "present": 12, "downloaded": 0, "failed": [],
                               "missing_upstream": [{"card_id": gone}]}) as refresh, \
             mock.patch.object(update, "ItemDownloads"):
            first = update.run_update(self.root, client=client, with_icons=True)
            second = update.run_update(self.root, client=client, with_icons=True)
        refresh.assert_called_once()
        self.assertEqual(first["todo"]["icons"], 0)
        self.assertEqual((second["icons"]["present"], second["icons"]["missing_upstream"]), (12, [{"card_id": gone}]))
        self.assertTrue(second["complete"])

    def test_paused_update_leaves_its_rest_as_todo(self):
        cards, _ = self.seed_catalog()
        extra = [{**cards[0], "enzaId": str(2040060100 + i), "cardUuid": f"66666666-7777-8888-9999-{100+i:012x}"} for i in range(3)]
        stop = self.root / update.STOP_FILE_NAME
        client, _, _ = self.catalog_client(0, cards=cards + extra, on_detail=lambda _d: stop.write_text("1"))
        with mock.patch.object(update, "cached_wiki_cards", return_value=[]):
            result = update.run_update(self.root, client=client, all_cards=True, stop_file=stop)
        self.assertEqual((result["status"], result["todo"]["details"]), ("paused", 2))
        self.assertEqual(library.load(self.root)["todo"]["details"], sorted(result["pending"]))

    def test_check_reports_steps_retries_and_stage_times(self):
        from urllib.error import URLError
        cards, _ = self.seed_catalog()
        client, _, _ = self.catalog_client(13, cards=cards)
        transport, failures = client.transport, [URLError("timed out")]
        def flaky(url, headers):
            if failures and "recentUpdate" in url:
                raise failures.pop()
            return transport(url, headers)
        client.transport = flaky
        release, events, real = update.threading.Event(), [], update.cached_cards
        def slow(root, stats=None):
            stats.update(done=5, total=13)
            release.wait(5)
            return real(root, stats)
        def progress(event):
            events.append(event)
            if event["step"] == "verify":
                release.set()
        log = update.StageLog(self.root / "run_logs")
        with mock.patch.object(update, "cached_cards", side_effect=slow):
            result = update.run_update(self.root, client=client, progress=progress, log=log)
        self.assertEqual(result["status"], "unchanged")
        self.assertEqual(events[0]["step"], "connect")
        retry = next(e for e in events if e.get("retry_in"))
        self.assertEqual((retry["retry_in"], retry["retry_kind"]), (1, "network"))
        self.assertTrue(any((e.get("attempt"), e.get("attempts")) == (2, imp.INDEX_ATTEMPTS) for e in events))
        self.assertTrue(any((e.get("verify_done"), e.get("verify_total")) == (5, 13) for e in events))
        self.assertEqual(list(result["stages"]), ["connect", "verify"])
        rows = [json.loads(line) for line in log.path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([r["stage"] for r in rows if r["event"] == "stage_end"], ["connect", "verify"])
        failed = next(r for r in rows if r["event"] == "request" and "error" in r)
        self.assertEqual((failed["path"], failed["error"]), ("/info/recentUpdate", "URLError: timed out"))
        self.assertEqual((rows[-1]["event"], rows[-1]["status"]), ("end", "unchanged"))

    def test_clean_pack_repairs_wiki_image_from_local_catalog_without_network_or_rewriting_sources(self):
        from PIL import Image
        from tools import ui_game_assets as assets, ui_game_assets_fetch as fetch
        cards, _ = self.seed_catalog()
        (self.root / "last-update.json").unlink()
        client, calls, _ = self.catalog_client(13, cards=cards)
        card_dir = assets.OUT_DIR / "cards"
        card_dir.mkdir()
        source = self.root / "wiki"
        source.mkdir()
        thumbs = []
        for row in cards:
            key = row["enzaId"]
            Image.new("RGB", (96, 96)).save(source / f"CardIcon-{key}.png")
            thumbs.append({"id": key, "src": f"game-assets/cards/{key}.png"})
        (assets.OUT_DIR / "manifest.js").write_text("export default {}")
        update.write_json(assets.OUT_DIR / "manifest.json", {"cards": thumbs, "p_cards": []})
        db = self.root / "db-cards.json"
        with mock.patch.multiple(fetch, DB_CARDS_FILE=db, WIKI_ICON_DIR=source, DB_ICON_DIR=self.root / "db",
                                 is_gitignored=lambda _: True), \
             mock.patch.object(assets, "DB_CARDS_FILE", db), mock.patch.object(assets, "build") as build, \
             mock.patch.object(update, "sync_host_assets", return_value=True), \
             mock.patch.object(fetch.Fetcher, "get", side_effect=AssertionError("network")), \
             mock.patch.object(update, "mirror_lists", side_effect=AssertionError("overwriting idol lists")):
            result = update.run_update(self.root, client=client, with_icons=True)
            self.assertEqual(result["catalog_check"], "recent")
            self.assertEqual(result["icons"]["present"], 13)
            self.assertTrue(assets.card_images_pending())
            build.assert_called_once()
        self.assertEqual(len(calls), 2)

    def test_recent_check_honours_server_backoff_without_trying_full_directory(self):
        cards, _ = self.seed_catalog()
        client, calls, _ = self.catalog_client(13, cards=cards)
        with mock.patch.object(client, "fetch_index", side_effect=imp.SourceBusy("retry later")) as fetch:
            result = update.run_update(self.root, client=client)
        self.assertEqual(result["status"], "stopped")
        self.assertEqual(result["error_kind"], "network")
        self.assertEqual(fetch.call_count, 1)
        self.assertTrue(fetch.call_args.args[0].endswith("/recentUpdate"))

    def test_recent_change_and_new_card_for_same_idol_need_one_directory(self):
        cards, _ = self.seed_catalog()
        cards[-1]["cardHash"] = "h2"
        cards.append({**cards[-1], "enzaId": "2040060020", "cardUuid": CARD["cardUuid"]})
        client, calls, details = self.catalog_client(14, cards=cards)
        with mock.patch.object(update, "installed_images", return_value=({row["enzaId"] for row in cards}, True)):
            self.assertEqual(update.check_updates(self.root, client),
                             {"state": "update_available", "todo": {"new": 1, "changed": 1, "details": 0, "icons": 0}})
        self.assertEqual([url.split("/")[-1] for url in calls], ["robots.txt", "recentUpdate", "idolInfo?idolId=1"])
        calls.clear()
        with mock.patch.object(update, "cached_wiki_cards", return_value=[]):
            result = update.run_update(self.root, client=client, all_cards=True)
        self.assertEqual(result["catalog_check"], "targeted")
        self.assertEqual(sum("/idolInfo?" in url for url in calls), 1)
        self.assertFalse(any(url.endswith("/idolList") for url in calls))
        self.assertEqual(set(details), {cards[-1]["enzaId"], cards[-2]["enzaId"]})
        self.assertEqual(len(details), 2)

    def test_targeted_merge_preserves_others_and_reuses_all_icon_lists(self):
        cards, _ = self.seed_catalog()
        extra = [{**cards[0], "enzaId": str(2040060100 + i), "idolId": owner,
                  "cardUuid": f"66666666-7777-8888-9999-{100+i:012x}"} for i, owner in enumerate((2, 2, 3))]
        client, calls, details = self.catalog_client(16, cards=cards + extra)
        progress = []
        with mock.patch.object(update, "cached_wiki_cards", return_value=[]), \
             mock.patch.object(update, "installed_images", return_value=({row["enzaId"] for row in cards}, True)), \
             mock.patch.object(update, "refresh_icons", return_value={"cards": 16, "present": 13, "downloaded": 3,
                                                                    "failed": []}) as refresh:
            result = update.run_update(self.root, client=client, all_cards=True, with_icons=True, progress=progress.append)
        self.assertEqual(result["catalog_check"], "targeted")
        self.assertEqual(result["updated_cards"], 3)
        self.assertEqual(set(details), {row["enzaId"] for row in extra})
        self.assertEqual([url.split("=")[-1] for url in calls if "/idolInfo?" in url], ["2", "3"])
        self.assertFalse(any(url.endswith("/idolList") for url in calls))
        self.assertEqual([(p["catalog_done"], p["catalog_total"]) for p in progress if "catalog_done" in p],
                         [(1, 2), (2, 2)])
        self.assertTrue(refresh.call_args.kwargs["local_lists"])
        self.assertEqual(refresh.call_args.kwargs["reuse_ids"], {row["enzaId"] for row in cards})
        groups = refresh.call_args.kwargs["lists"]
        self.assertEqual([len(groups[i]["cardLists"]) for i in (1, 2, 3)], [13, 2, 1])
        self.assertEqual(json.loads((self.root / "catalog.json").read_text(encoding="utf-8")), cards + extra)

    def test_partial_idol_directory_cannot_replace_catalog(self):
        cards, _ = self.seed_catalog()
        path = self.root / "catalog.json"
        before = path.read_bytes()
        cards[-1]["cardHash"] = "h2"
        client, calls, details = self.catalog_client(12, cards=cards[1:])
        result = update.run_update(self.root, client=client)
        self.assertEqual(result["status"], "stopped")
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse(details)
        self.assertEqual(len(calls), 3)

    def test_recent_window_with_no_overlap_recovers_more_than_twelve_new_cards(self):
        cards, _ = self.seed_catalog()
        extra = [{**cards[0], "enzaId": str(2040060100 + i), "releaseDate": "2026-12-21",
                  "cardUuid": f"66666666-7777-8888-9999-{100+i:012x}"} for i in range(13)]
        client, calls, details = self.catalog_client(26, cards=cards + extra)
        self.assertEqual(update.check_updates(self.root, client)["state"], "update_available")
        self.assertEqual(len(calls), 2)
        with mock.patch.object(update, "cached_wiki_cards", return_value=[]):
            result = update.run_update(self.root, client=client, all_cards=True)
        self.assertTrue(any(url.endswith("/idolList") for url in calls))
        self.assertEqual(result["catalog_check"], "full")
        self.assertEqual(set(details), {row["enzaId"] for row in extra})
        self.assertEqual(result["local_cards"], 26)

    def test_invalid_recent_feed_uses_directory(self):
        cards, _ = self.seed_catalog()
        cards[0]["cardHash"] = "h2"
        client, calls, _ = self.catalog_client(13, cards=cards, recent=cards[-1:])
        with mock.patch.object(update, "cached_wiki_cards", return_value=[]):
            result = update.run_update(self.root, client=client, all_cards=True)
        self.assertTrue(any(url.endswith("/idolList") for url in calls))
        self.assertEqual(result["catalog_check"], "full")
        self.assertEqual(result["changed"], [cards[0]["enzaId"]])

    def test_all_initializes_empty_library_in_bounded_atomic_batches(self):
        client, calls, details = self.catalog_client(205)
        progress = []
        with mock.patch.object(update, "cached_wiki_cards", return_value=[]):
            result = update.run_update(self.root, client=client, all_cards=True, progress=progress.append)
        self.assertEqual(result["status"], "updated")
        self.assertTrue(result["complete"])
        self.assertTrue(result["cards_complete"])
        self.assertEqual(result["local_cards"], 205)
        self.assertEqual(result["updated_cards"], 205)
        self.assertEqual(result["remaining_cards"], 0)
        self.assertEqual(len(result["added"]), 205)
        self.assertEqual(result["changed"], [])
        self.assertEqual(result["pending"], [])
        self.assertEqual(result["completed_batches"], 3)
        sizes = [len(json.loads((self.root / path / "manifest.json").read_text())["entries"])
                 for path in result["snapshots"]]
        self.assertEqual(sizes, [100, 100, 5])
        self.assertEqual(len(update.cached_cards(self.root)), 205)
        self.assertEqual(len(set(details)), 205)
        self.assertEqual(sum(url.endswith("/idolList") for url in calls), 1)
        self.assertEqual(sum("/idolInfo?" in url for url in calls), 1)
        self.assertEqual(progress[0]["phase"], "catalog")
        self.assertIsNone(progress[0]["total_cards"])
        details = [row for row in progress if row["phase"] == "rest"]   # no owned list: every card is "rest"
        self.assertEqual(details[-1]["updated_cards"], 205)
        self.assertEqual((details[-1]["rest_done"], details[-1]["rest_total"], details[-1]["eta_s"]), (205, 205, 0))
        self.assertEqual([row["published"] for row in progress if "published" in row], [100, 100, 5])
        self.assertFalse(details[-1]["owned_known"])
        self.assertTrue(all(row["event"] == "card_library_progress" for row in progress))

    def test_all_unchanged_library_does_not_fetch_details_or_rebuild(self):
        client, _, _ = self.catalog_client(1)
        with mock.patch.object(update, "cached_wiki_cards", return_value=[]):
            update.run_update(self.root, client=client, all_cards=True)
        client, _, details = self.catalog_client(1, fail_after=0)
        with mock.patch.object(update.converter, "convert_snapshot", side_effect=AssertionError("conversion")):
            result = update.run_update(self.root, client=client, all_cards=True)
        self.assertEqual(result["status"], "unchanged")
        self.assertTrue(result["complete"])
        self.assertEqual(result["local_cards"], 1)
        self.assertEqual(result["updated_cards"], 0)
        self.assertEqual(result["completed_batches"], 0)
        self.assertEqual(details, [])
        self.assertEqual(len(list(self.root.glob("snapshot-*"))), 1)

    def test_all_failure_keeps_enabled_batch_and_reports_remaining_not_success(self):
        client, _, details = self.catalog_client(205, fail_after=103)
        with mock.patch.object(update, "cached_wiki_cards", return_value=[]), \
             mock.patch.object(update, "refresh_icons") as icons:
            result = update.run_update(self.root, client=client, all_cards=True, with_icons=True)
        self.assertEqual(result["status"], "stopped")
        self.assertFalse(result["complete"])
        self.assertFalse(result["cards_complete"])
        # 2026-12-15: the 3 cards of the interrupted batch are published too (partial data stays usable)
        self.assertEqual(result["local_cards"], 103)
        self.assertEqual(result["updated_cards"], 103)
        self.assertEqual(result["remaining_cards"], 102)
        self.assertEqual(len(result["pending"]), 102)
        self.assertEqual(result["completed_batches"], 1)
        self.assertEqual(len(update.cached_cards(self.root)), 103)
        self.assertEqual(len(details), 103)
        self.assertIn("detail unavailable", result["error"])
        self.assertTrue(result["resumable"])
        icons.assert_called_once()           # 2026-11-23: images come first, before any card detail
        self.assertEqual(list(self.root.glob("pending-*")), [])

    def test_default_still_only_fetches_one_batch(self):
        client, _, details = self.catalog_client(3)
        with mock.patch.object(update, "cached_wiki_cards", return_value=[]):
            result = update.run_update(self.root, client=client, max_cards=2)
        self.assertEqual(result["status"], "updated")
        self.assertFalse(result["complete"])
        self.assertEqual(result["updated_cards"], 2)
        self.assertEqual(result["remaining_cards"], 1)
        self.assertEqual(len(details), 2)

    def test_cli_all_failure_prints_and_saves_partial_summary(self):
        client, _, _ = self.catalog_client(3, fail_after=1)
        with mock.patch.object(update, "DEFAULT_ROOT", self.root), \
             mock.patch.object(update, "DEFAULT_PROFILE", self.root / "no-profile.json"), \
             mock.patch.object(update.imp, "Importer", return_value=client), \
             mock.patch.object(update, "cached_wiki_cards", return_value=[]), \
             mock.patch.object(update, "print_json") as output:
            code = update.main(["--fetch", "--all", "--max-cards", "1"])
        self.assertEqual(code, 1)
        result = output.call_args.args[0]
        self.assertEqual(result["updated_cards"], 1)
        self.assertEqual(result["remaining_cards"], 2)
        self.assertFalse(result["complete"])
        self.assertEqual(json.loads((self.root / "last-update.json").read_text()), result)

    def test_cli_progress_is_json_lines_on_stderr_only(self):
        client, _, _ = self.catalog_client(2)
        stdout, stderr = io.BytesIO(), io.BytesIO()
        with mock.patch.object(update, "DEFAULT_ROOT", self.root), \
             mock.patch.object(update, "DEFAULT_PROFILE", self.root / "no-profile.json"), \
             mock.patch.object(update.imp, "Importer", return_value=client), \
             mock.patch.object(update, "cached_wiki_cards", return_value=[]), \
             mock.patch.object(update.sys, "stdout", mock.Mock(buffer=stdout)), \
             mock.patch.object(update.sys, "stderr", mock.Mock(buffer=stderr)):
            code = update.main(["--fetch", "--all", "--max-cards", "1", "--progress-json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(stdout.getvalue())["updated_cards"], 2)
        events = [json.loads(line) for line in stderr.getvalue().splitlines()]
        counts = [row["updated_cards"] for row in events]
        self.assertEqual((counts[0], counts[-1], sorted(counts)), (0, 2, counts))
        self.assertTrue(all(row["event"] == "card_library_progress" for row in events))

    def test_all_summary_preserves_added_and_changed_across_batches(self):
        client, _, _ = self.catalog_client(1)
        with mock.patch.object(update, "cached_wiki_cards", return_value=[]):
            update.run_update(self.root, client=client)
        client, _, details = self.catalog_client(3)
        # Change the catalogue and detail hash together, retaining exact identity.
        transport = client.transport
        def changed_transport(url, headers):
            status, response_headers, body = transport(url, headers)
            return status, response_headers, body.replace(b'"h1"', b'"h2"')
        client.transport = changed_transport
        with mock.patch.object(update, "cached_wiki_cards", return_value=[]):
            result = update.run_update(self.root, client=client, all_cards=True, max_cards=1)
        self.assertEqual(result["added"], ["2040060001", "2040060002"])
        self.assertEqual(result["changed"], ["2040060000"])
        self.assertEqual(result["updated_cards"], 3)
        self.assertEqual(len(set(details)), 3)
        self.assertTrue(result["complete"])

    def test_catalog_failure_still_returns_incomplete_machine_summary(self):
        with mock.patch.object(update, "fetch_catalog", side_effect=OSError("offline catalogue")):
            result = update.run_update(self.root, client=mock.Mock(), all_cards=True)
        self.assertEqual(result["status"], "stopped")
        self.assertFalse(result["complete"])
        self.assertEqual(result["updated_cards"], 0)
        self.assertIsNone(result["remaining_cards"])
        self.assertEqual(result["snapshots"], [])

    def test_batch_limit_cannot_exceed_importer_cap(self):
        with self.assertRaises(imp.ImportRefused):
            update.apply_update(self.root, self.index, update.update_plan(self.index, {}),
                                mock.Mock(), max_cards=imp.HARD_MAX_IDS + 1)
        self.assertFalse(list(self.root.glob("pending-*")))

    def test_icon_cache_writes_without_git_in_a_portable_install(self):
        from tools import ui_game_assets_fetch as fetch
        update.write_json(self.root / "PACKAGE_MANIFEST.json", {"name": "MaaShinyColors"})
        update.write_json(self.root / "project_policy.json", {})
        destination = self.root / "dev_assets/private/game-assets-src/icon.png"
        with mock.patch.object(fetch, "ROOT", self.root), mock.patch.object(fetch, "is_gitignored", return_value=False):
            fetch._write(destination, b"icon")
            with self.assertRaises(ValueError):
                fetch._write(self.root / "icon.png", b"outside cache")
        self.assertEqual(destination.read_bytes(), b"icon")

    def test_icon_path_reuses_fetcher_without_rebuild_when_unchanged(self):
        from tools import ui_game_assets_fetch as fetch
        from tools import ui_game_assets as assets
        path = self.root / "cards.json"
        update.write_json(path, {"cards": [CARD]})
        with mock.patch.object(fetch, "DB_CARDS_FILE", path), mock.patch.object(fetch, "Fetcher"), \
             mock.patch.object(fetch, "fetch_db", return_value={"downloaded": 0, "stopped": None, "failed": []}), \
             mock.patch.object(assets, "build") as build:
            self.assertFalse(update.refresh_icons()["rebuilt"])
            build.assert_not_called()

    def test_new_install_gets_item_icons_and_a_built_manifest(self):
        # 2026-11-22: a fresh package had no ui/game-assets at all; item icons arrive with the card icons and the
        # assets are built even when no card icon changed
        from tools import ui_game_assets_fetch as fetch
        from tools import ui_game_assets as assets
        path = self.root / "cards.json"
        update.write_json(path, {"cards": [CARD]})
        (self.root / "game-assets" / "manifest.json").unlink()
        self.items = [{"id": "a", "status": "downloaded"}, {"id": "b", "status": "sha256_changed"}]
        with mock.patch.object(fetch, "DB_CARDS_FILE", path), mock.patch.object(fetch, "Fetcher"),              mock.patch.object(fetch, "fetch_db", return_value={"downloaded": 0, "stopped": None, "failed": []}),              mock.patch.object(assets, "build") as build, mock.patch.object(update, "sync_host_assets", return_value=True):
            result = update.refresh_icons()
        build.assert_called_once()
        self.assertEqual((result["rebuilt"], result["items_downloaded"], result["items_failed"]), (True, 1, 1))

    def test_changed_and_removed_are_separate_no_deletion(self):
        previous = {CARD["enzaId"]: {"card_hash": "old", "card_uuid": CARD["cardUuid"]}, "1040130050": {}}
        report = update.update_plan(self.index, previous)
        self.assertEqual(report["changed"], [CARD["enzaId"]])
        self.assertEqual(report["absent_from_catalog"], ["1040130050"])
        self.assertEqual(report["added"], [])

    def test_missing_one_icon_still_rebuilds_the_other_available_cards(self):
        from tools import ui_game_assets_fetch as fetch
        from tools import ui_game_assets as assets
        path = self.root / "cards.json"
        update.write_json(path, {"cards": [CARD]})
        report = {"downloaded": 1, "stopped": None, "failed": [{"card_id": "old-card"}]}
        with mock.patch.object(fetch, "DB_CARDS_FILE", path), mock.patch.object(fetch, "Fetcher"), \
             mock.patch.object(fetch, "fetch_db", return_value=report), mock.patch.object(assets, "build") as build, \
             mock.patch.object(update, "sync_host_assets", return_value=True) as sync:
            result = update.refresh_icons()
        build.assert_called_once()
        sync.assert_called_once()
        self.assertTrue(result["rebuilt"])
        self.assertTrue(result["host_synced"])
        self.assertEqual(len(result["failed"]), 1)

    def test_complete_catalog_builds_available_icons_after_download_budget_stop(self):
        from tools import ui_game_assets_fetch as fetch
        from tools import ui_game_assets as assets
        path = self.root / "cards.json"
        update.write_json(path, {"cards": [CARD]})
        report = {"downloaded": 1, "stopped": "budget", "failed": [], "catalog_complete": True}
        with mock.patch.object(fetch, "DB_CARDS_FILE", path), mock.patch.object(fetch, "Fetcher"), \
             mock.patch.object(fetch, "fetch_db", return_value=report), mock.patch.object(assets, "build") as build, \
             mock.patch.object(update, "sync_host_assets", return_value=True):
            self.assertTrue(update.refresh_icons()["rebuilt"])
        build.assert_called_once()

    def test_icon_failure_keeps_completed_card_summary(self):
        client, _, _ = self.catalog_client(1)
        progress = []
        with mock.patch.object(update, "cached_wiki_cards", return_value=[]), \
             mock.patch.object(update, "refresh_icons", return_value={"failed": ["missing"]}):
            result = update.run_update(self.root, client=client, all_cards=True, with_icons=True,
                                       progress=progress.append)
        self.assertEqual(result["status"], "stopped")
        self.assertFalse(result["complete"])
        self.assertTrue(result["cards_complete"])
        self.assertEqual(result["local_cards"], 1)
        phases = [row["phase"] for row in progress]
        self.assertEqual(phases[0], "catalog")                 # 2026-12-15: the catalogue lists the icons
        self.assertLess(phases.index("icons"), phases.index("rest"))   # images before any card detail
        self.assertEqual(progress[-1]["updated_cards"], 1)

    def test_portable_host_receives_generated_assets_without_personal_files(self):
        source = self.root / "ui" / "game-assets"
        source.mkdir(parents=True)
        (source / "manifest.js").write_text("export default {};", encoding="utf-8")
        (source / "owned-levels.js").write_text("old-source-levels", encoding="utf-8")
        with mock.patch.object(update, "ROOT", self.root):
            self.assertFalse(update.sync_host_assets(source))
            host = self.root / "host"
            (host / "ui").mkdir(parents=True)
            (host / "MaaShinyColors.BrowserHost.exe").write_bytes(b"fixture")
            (host / "ui" / "index.html").write_text("fixture", encoding="utf-8")
            target = host / "ui" / "game-assets"
            target.mkdir()
            (target / "owned-levels.js").write_text("current-levels", encoding="utf-8")
            personal = self.root / "profile.json"
            personal.write_bytes(b"keep")
            self.assertTrue(update.sync_host_assets(source))
            self.assertEqual((target / "manifest.js").read_bytes(), (source / "manifest.js").read_bytes())
            self.assertEqual((target / "owned-levels.js").read_text(encoding="utf-8"), "current-levels")
            self.assertEqual(personal.read_bytes(), b"keep")

    def test_catalog_uses_full_idol_lists_and_rejects_partial(self):
        client = mock.Mock()
        client.fetch_index.side_effect = [[{"idolId": 1}], {"cardLists": [CARD]}]
        self.assertEqual(set(update.fetch_catalog(client, self.root)), {CARD["enzaId"]})
        urls = [call.args[0] for call in client.fetch_index.call_args_list]
        self.assertEqual(urls, [imp.API_BASE + "/info/idolList", imp.API_BASE + "/info/idolInfo?idolId=1"])
        catalog = (self.root / "catalog.json").read_bytes()
        client.fetch_index.side_effect = [[{"idolId": 1}], {"cardLists": []}]
        with self.assertRaises(imp.ImportRefused):
            update.fetch_catalog(client, self.root)
        self.assertEqual((self.root / "catalog.json").read_bytes(), catalog)

    def test_index_etag_reuses_verified_cache(self):
        calls = []
        responses = [(200, {}, b""), (200, {"Content-Type": "application/json", "ETag": "one"}, b"[]"),
                     (304, {}, b"")]
        def transport(url, headers):
            calls.append((url, headers))
            return responses.pop(0)
        client = imp.Importer(self.root, transport=transport, sleep=lambda _: None, clock=lambda: 0)
        url = imp.API_BASE + "/info/idolList"
        self.assertEqual(client.fetch_index(url, self.root), [])
        self.assertEqual(client.fetch_index(url, self.root), [])
        self.assertEqual(calls[-1][1]["If-None-Match"], "one")

    def test_damaged_index_cache_is_asked_again(self):
        url = f"{imp.API_BASE}/info/recentUpdate"
        cache = self.root / "index-cache"
        reply = lambda *_: (200, {"Content-Type": "application/json", "ETag": "e1"}, b"[1]")
        def ask():
            client = imp.Importer(self.root, transport=lambda u, h: (200, {}, b"") if u.endswith("robots.txt") else reply(),
                                  sleep=lambda _: None, clock=lambda: 0)
            return client.fetch_index(url, cache)
        self.assertEqual(ask(), [1])
        meta = next(cache.glob("*.meta.json"))
        for damaged in (b"", b'{"url"', b"\x00" * 64, b"[]", b"\xff\xfe"):
            with self.subTest(damaged):
                meta.write_bytes(damaged)
                self.assertEqual(ask(), [1])
                self.assertEqual(json.loads(meta.read_text(encoding="utf-8"))["etag"], "e1")
        self.assertEqual(list(cache.glob("*.part")), [])

    def test_pause_pressed_while_the_updater_starts_is_kept(self):
        stop = self.root / update.STOP_FILE_NAME
        seen = []
        def run(_root, **kwargs):
            seen.append(kwargs["stop_file"].exists())
            return {"status": "paused"}
        with mock.patch.object(update, "DEFAULT_ROOT", self.root), mock.patch.object(update, "run_update", run), \
                mock.patch.object(update, "print_json"):
            for host in (["--progress-json"], []):   # the panel's own start already cleared the old request
                stop.write_text("pause", encoding="utf-8")
                self.assertEqual(update.main(["--fetch", *host]), 0)
        self.assertEqual(seen, [True, False])

    def test_interrupted_host_copy_is_completed_by_the_next_one(self):
        source, host = self.root / "ui" / "game-assets", self.root / "host"
        (source / "cards").mkdir(parents=True)
        (source / "cards" / "1.png").write_bytes(b"new")
        for name in ("manifest.json", "manifest.js"):
            (source / name).write_text("new", encoding="utf-8")
        target = host / "ui" / "game-assets"
        target.mkdir(parents=True)
        (host / "MaaShinyColors.BrowserHost.exe").write_bytes(b"fixture")
        (host / "ui" / "index.html").write_text("fixture", encoding="utf-8")
        (target / "manifest.json").write_text("old", encoding="utf-8")
        with mock.patch.object(update, "ROOT", self.root):
            with mock.patch.object(update.shutil, "copytree", side_effect=OSError("in use")), self.assertRaises(OSError):
                update.sync_host_assets(source)
            # the list still says "old", so the start-up comparison repairs the copy
            self.assertEqual((target / "manifest.json").read_text(encoding="utf-8"), "old")
            self.assertTrue(update.sync_host_assets(source))
        self.assertEqual((target / "manifest.json").read_text(encoding="utf-8"), "new")

    def test_index_endpoint_queries_are_bounded(self):
        for query in ("", "?idolId=-1", "?idolId=1&extra=1", "?idolId=10000"):
            with self.assertRaises(imp.ImportRefused):
                imp.check_url(imp.API_BASE + "/info/idolInfo" + query)
        imp.check_url(imp.API_BASE + "/info/idolInfo?idolId=1")


    def test_startup_check_writes_only_the_index_and_never_fetches_details(self):
        catalog = self.root / "catalog.json"
        update.write_json(catalog, [CARD])
        def files():
            return {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*") if p.is_file()
                    and p.name != library.INDEX_NAME and p.parent.name != "index-cache"}
        with mock.patch.object(update, "installed_images", return_value=({CARD["enzaId"]}, True)):
            self.assertEqual(library.load(self.root)["todo"], {})
            update.apply_update(self.root, self.index, update.update_plan(self.index, {}), self.client(), wiki_cards=[])
        before = files()
        for card, expected in ((CARD, "current"), ({**CARD, "cardHash": "h2"}, "update_available")):
            with self.subTest(expected=expected):
                responses = iter([(200, {}, b""),
                                  (200, {"Content-Type": "application/json"}, b'[{"idolId":1}]'),
                                  (200, {"Content-Type": "application/json"}, json.dumps({"cardLists": [card]}).encode())])
                client = imp.Importer(self.root, transport=lambda *_: next(responses), sleep=lambda _: None, clock=lambda: 0)
                with mock.patch.object(update, "installed_images", return_value=({CARD["enzaId"]}, True)):
                    self.assertEqual(update.check_updates(self.root, client)["state"], expected)
                self.assertEqual(client.requests, 3)
                self.assertEqual(files(), before)

    def test_importer_retries_transient_errors_and_not_404(self):
        from urllib.error import URLError

        sleeps = []
        responses = iter([
            URLError("timed out"),
            (503, {}, b"unavailable"),
            (200, {"Content-Type": "application/json"}, b"{}"),
        ])

        def transport(*_):
            item = next(responses)
            if isinstance(item, Exception):
                raise item
            return item

        client = imp.Importer(self.root, transport=transport, sleep=sleeps.append, clock=lambda: 0)
        status, _, body = client._get(f"{imp.API_BASE}/info/idolList")
        self.assertEqual((status, body, client.requests), (200, b"{}", 3))
        self.assertEqual(sleeps[:1], [1.0])    # 2026-12-15: 1 s, 2 s, 4 s backoff
        self.assertIn(2.0, sleeps)

        sleeps.clear()
        client_404 = imp.Importer(self.root, transport=lambda *_: (404, {}, b""), sleep=sleeps.append, clock=lambda: 0)
        with self.assertRaises(imp.ImportRefused):
            client_404._get(f"{imp.API_BASE}/info/idolList")
        self.assertEqual((client_404.requests, sleeps), (1, []))

    def test_refresh_icons_emits_progress_and_rebuilds_partial_catalog(self):
        from tools import ui_game_assets_fetch as fetch
        from tools import ui_game_assets as assets

        path = self.root / "cards.json"
        update.write_json(path, {"cards": [CARD]})
        events = []

        def fake_fetch_db(_fetcher, refresh_list=False, progress=None):
            self.assertTrue(refresh_list)
            if progress is not None:
                progress(1, 3)
                progress(3, 3)
            return {"downloaded": 2, "stopped": "rate_limit", "failed": [], "catalog_complete": False}

        with mock.patch.object(fetch, "DB_CARDS_FILE", path), mock.patch.object(fetch, "Fetcher"), \
             mock.patch.object(fetch, "fetch_db", side_effect=fake_fetch_db), \
             mock.patch.object(assets, "build") as build, \
             mock.patch.object(update, "sync_host_assets", return_value=True):
            rep = update.refresh_icons(progress=events.append)
        build.assert_called_once()
        self.assertTrue(rep["rebuilt"])
        self.assertEqual(events, [
            {"event": "card_library_progress", "phase": "icons", "updated_icons": 1, "total_icons": 3,
             "updated_cards": 0, "total_cards": None},
            {"event": "card_library_progress", "phase": "icons", "updated_icons": 3, "total_icons": 3,
             "updated_cards": 0, "total_cards": None},
        ])


def dated_cards(count):
    """Cards with release dates and rarities: id i released on day i, every third an SR."""
    return [{**CARD, "enzaId": str(2040060000 + i), "cardUuid": f"66666666-7777-8888-9999-{i:012x}",
             "cardType": "S_SR" if i % 3 == 0 else "S_SSR", "releaseDate": f"2026-01-{1 + i // 2:02d}"}
            for i in range(count)]


class CardLibraryOrderTest(unittest.TestCase):
    """2026-12-15 (user-approved): catalogue -> art -> owned details -> the rest; pause/resume; re-prioritise."""
    setUp = CardLibraryUpdateTest.setUp
    catalog_client = CardLibraryUpdateTest.catalog_client

    def write_owned(self, ids):
        path = self.root / "profile.json"
        update.write_json(path, {"schema_version": 1, "prefs": {"owned_cards": {
            "p": [], "s": sorted(ids)}}})
        return path

    def run_lib(self, client, **kwargs):
        with mock.patch.object(update, "cached_wiki_cards", return_value=[]):
            return update.run_update(self.root, client=client, all_cards=True, **kwargs)

    def test_fresh_install_orders_newest_then_higher_rarity(self):
        cards = dated_cards(6)   # days: 0,1 -> 01; 2,3 -> 02; 4,5 -> 03
        client, _, details = self.catalog_client(0, cards=cards)
        progress = []
        result = self.run_lib(client, owned_profile=self.root / "missing.json", progress=progress.append)
        self.assertEqual(details, ["2040060005", "2040060004", "2040060002", "2040060003", "2040060001", "2040060000"])
        self.assertFalse(result["owned_known"])
        self.assertTrue(all(row["phase"] != "owned" for row in progress))
        self.assertTrue(result["complete"])

    def test_owned_cards_first_in_their_own_batch_and_marked_ready(self):
        cards = dated_cards(6)
        client, _, details = self.catalog_client(0, cards=cards)
        profile = self.write_owned(["2040060000", "2040060003"])
        progress = []
        result = self.run_lib(client, owned_profile=profile, progress=progress.append)
        self.assertEqual(details[:2], ["2040060003", "2040060000"])
        first = json.loads((self.root / result["snapshots"][0] / "manifest.json").read_text())["entries"]
        self.assertEqual(sorted(e["enza_id"] for e in first), ["2040060000", "2040060003"])
        ready = next(i for i, row in enumerate(progress) if row["owned_ready"])
        self.assertEqual(progress[ready]["owned_done"], 2)
        self.assertEqual(progress[ready]["rest_done"], 0)       # owned data usable before any other card
        self.assertTrue((result["owned_ready"], result["owned_total"]) == (True, 2))
        self.assertIn("owned_ready", result["timings"])

    def test_scan_finishing_mid_download_reprioritises_the_queue(self):
        cards = dated_cards(8)
        profile = self.root / "profile.json"
        def scan_done(details):
            if len(details) == 2:   # the owned-card scan saves the profile while details download
                self.write_owned(["2040060000", "2040060001"])
        client, _, details = self.catalog_client(0, cards=cards, on_detail=scan_done)
        result = self.run_lib(client, owned_profile=profile)
        self.assertEqual(details[:2], ["2040060007", "2040060006"])        # default order before the scan
        self.assertEqual(details[2:4], ["2040060001", "2040060000"])       # owned cards jump the queue
        self.assertEqual(result["reprioritised"], 1)
        self.assertEqual(len(set(details)), 8)
        self.assertTrue(result["complete"] and result["owned_ready"])

    def test_invalid_owned_group_does_not_abort_update_or_hide_valid_group(self):
        client, _, details = self.catalog_client(3)
        profile = self.root / "profile.json"
        update.write_json(profile, {"prefs": {"owned_cards": {"p": 3, "s": ["2040060000"]}}})
        result = self.run_lib(client, owned_profile=profile)
        self.assertTrue(result["complete"])
        self.assertEqual((result["owned_total"], details[0]), (1, "2040060000"))

    def test_unlisted_owned_card_is_not_ready(self):
        client, _, _ = self.catalog_client(3)
        result = self.run_lib(client, owned_profile=self.write_owned(["2040069999"]))
        self.assertFalse(result["owned_ready"])

    def test_cache_read_error_before_planning_does_not_imply_ready(self):
        client, _, _ = self.catalog_client(3)
        profile = self.write_owned(["2040060002"])
        with mock.patch.object(update, "cached_cards", side_effect=OSError("unreadable")):
            result = self.run_lib(client, owned_profile=profile)
        self.assertEqual(result["status"], "stopped")
        self.assertEqual((result["owned_ready"], result["owned_done"], result["remaining_cards"]), (False, 0, None))

    def test_failed_publish_does_not_mark_owned_cards_as_usable(self):
        client, _, _ = self.catalog_client(3)
        profile = self.write_owned(["2040060002"])
        events = []
        with mock.patch.object(update, "publish_stage", side_effect=OSError("disk full")):
            result = self.run_lib(client, owned_profile=profile, progress=events.append)
        self.assertEqual(result["status"], "stopped")
        self.assertFalse(any(e["owned_ready"] for e in events))
        self.assertFalse(result["owned_ready"])
        self.assertEqual((result["local_cards"], result["owned_done"], result["remaining_cards"]), (0, 0, 3))

    def test_failed_reprioritisation_publish_stops_and_resumes(self):
        def scan_done(details):
            if len(details) == 1:
                self.write_owned(["2040060000"])

        client, _, _ = self.catalog_client(3, on_detail=scan_done)
        with mock.patch.object(update, "publish_stage", side_effect=OSError("disk full")):
            result = self.run_lib(client, owned_profile=self.root / "profile.json")
        self.assertEqual((result["status"], result["remaining_cards"]), ("stopped", 3))
        self.assertFalse(result["complete"])
        client, _, details = self.catalog_client(3)
        resumed = self.run_lib(client, owned_profile=self.root / "profile.json")
        self.assertEqual((resumed["local_cards"], len(details)), (3, 2))

    def test_network_stop_does_not_publish_drifted_card(self):
        client, _, _ = self.catalog_client(3, fail_after=1)
        transport = client.transport

        def drift(url, headers):
            status, response, body = transport(url, headers)
            if "CardInfo" in url:
                body = body.replace(b'"h1"', b'"drift"')
            return status, response, body

        client.transport = drift
        result = self.run_lib(client)
        self.assertEqual((result["status"], result["remaining_cards"]), ("stopped", 3))
        self.assertEqual(update.cached_cards(self.root), {})
        client, _, details = self.catalog_client(3)
        self.assertTrue(self.run_lib(client)["complete"])
        self.assertEqual(len(details), 3)

    def test_pause_keeps_fetched_cards_and_resume_fetches_only_the_rest(self):
        stop = self.root / update.STOP_FILE_NAME
        client, _, details = self.catalog_client(5, on_detail=lambda d: len(d) == 2 and stop.write_text("1"))
        result = self.run_lib(client, stop_file=stop)
        self.assertEqual((result["status"], result["resumable"], result["error_kind"]), ("paused", True, "paused"))
        self.assertEqual(result["local_cards"], 2)
        self.assertEqual(len(details), 2)
        stop.unlink()
        client, _, details = self.catalog_client(5)
        result = self.run_lib(client, stop_file=stop)
        self.assertEqual(len(details), 3)
        self.assertTrue(result["complete"])
        self.assertEqual(result["local_cards"], 5)

    def test_killed_run_is_salvaged_without_refetching(self):
        # a kill leaves pending-* with per-card files; the next run enables them and fetches only the others
        client, _, _ = self.catalog_client(4, fail_after=2)
        with mock.patch.object(update, "publish_stage", side_effect=OSError("killed before publishing")):
            self.run_lib(client)
        self.assertEqual(len(list(self.root.glob("pending-*"))), 1)
        self.assertEqual(update.cached_cards(self.root), {})
        client, _, details = self.catalog_client(4)
        result = self.run_lib(client)
        self.assertEqual(len(details), 2)
        self.assertTrue(any(name.endswith("-resumed") for name in result["snapshots"]))
        self.assertEqual(result["local_cards"], 4)
        self.assertEqual(list(self.root.glob("pending-*")), [])

    def test_network_stop_is_resumable_with_kind(self):
        from urllib.error import URLError
        client, _, details = self.catalog_client(3)
        transport = client.transport
        def offline(url, headers):
            if "CardInfo" in url and details:
                raise URLError("offline")
            return transport(url, headers)
        client.transport = offline
        result = self.run_lib(client)
        self.assertEqual((result["status"], result["error_kind"], result["resumable"]), ("stopped", "network", True))
        self.assertEqual(result["local_cards"], 1)

    def broken_details(self, count, bad, answer):
        """A catalogue whose listed cards answer ``answer`` (an exception, or a change of the good body)."""
        client, _, details = self.catalog_client(count)
        transport = client.transport

        client.asked = []

        def send(url, headers):
            client.asked.append(url)
            card_id = next((key for key in bad if url.endswith(f"-{int(key) - 2040060000:012x}")), None)
            if card_id is None:
                return transport(url, headers)
            if isinstance(answer, Exception):
                raise answer
            status, response, body = transport(url, headers)
            return status, response, answer(body)
        client.transport = send
        return client, details

    def test_one_unusable_card_never_blocks_the_others(self):
        from urllib.error import HTTPError
        bad = "2040060002"
        cases = {
            "404": HTTPError("https://api.shinycolors.moe/x", 404, "Not Found", {}, None),
            "500": HTTPError("https://api.shinycolors.moe/x", 500, "Internal Server Error", {}, None),
            "identity": lambda body: body.replace(b"2040060002", b"2040069999"),
            "hash": lambda body: body.replace(b'"h1"', b'"newer"'),
            "not_json": lambda body: b"<html>",
        }
        for name, answer in cases.items():
            with self.subTest(name):
                client, _ = self.broken_details(4, [bad], answer)
                events = []
                result = self.run_lib(client, progress=events.append)
                self.assertEqual((result["status"], result["error_kind"]), ("updated", None))
                self.assertEqual((result["local_cards"], result["remaining_cards"], result["pending"]), (3, 1, [bad]))
                self.assertFalse(result["complete"] or result["cards_complete"])
                self.assertEqual([row["card_id"] for row in result["skipped"]], [bad])
                self.assertNotIn(bad, update.cached_cards(self.root))
                client, _, details = self.catalog_client(4)      # the source is repaired: only that card is fetched
                repaired = self.run_lib(client)
                self.assertTrue(repaired["complete"])
                self.assertEqual((details, repaired["skipped"]), ([bad], []))
            for folder in (*self.root.glob("snapshot-*"), *self.root.glob("pending-*")):
                shutil.rmtree(folder)

    def test_only_unusable_cards_left_ends_without_an_empty_snapshot(self):
        from urllib.error import HTTPError
        client, _ = self.broken_details(1, ["2040060000"], HTTPError("https://api.shinycolors.moe/x", 404, "Not Found", {}, None))
        result = self.run_lib(client)
        self.assertEqual((result["status"], result["updated_cards"], result["remaining_cards"]), ("unchanged", 0, 1))
        self.assertEqual((list(self.root.glob("snapshot-*")), list(self.root.glob("pending-*"))), ([], []))

    def test_source_that_answers_no_card_stops_after_a_few(self):
        from urllib.error import HTTPError
        for code, kind in ((404, "error"), (503, "network")):
            with self.subTest(code):
                error = HTTPError("https://api.shinycolors.moe/x", code, "x", {}, None)
                client, _ = self.broken_details(30, [str(2040060000 + i) for i in range(30)], error)
                result = self.run_lib(client)
                self.assertEqual((result["status"], result["error_kind"]), ("stopped", kind))
                self.assertEqual(result["remaining_cards"], 30)
                self.assertLessEqual(len({path for path in client.asked if "CardInfo" in path}), imp.MAX_BAD_CARDS)

    def test_offline_check_keeps_a_complete_library_complete(self):
        from urllib.error import URLError
        client, _, _ = self.catalog_client(0, cards=dated_cards(12))
        self.assertTrue(self.run_lib(client)["cards_complete"])
        def offline(url, headers):
            raise URLError("offline")
        client, _, _ = self.catalog_client(0, cards=dated_cards(12))
        client.transport = offline
        result = self.run_lib(client)
        self.assertEqual((result["status"], result["error_kind"], result["failed_phase"]), ("stopped", "network", "catalog"))
        self.assertEqual((result["cards_complete"], result["local_cards"], result["catalog_cards"]), (True, 12, 12))
        # one missing detail file: the same interruption must stay incomplete
        manifest = next(self.root.glob("snapshot-*/manifest.json"))
        (manifest.parent / json.loads(manifest.read_text(encoding="utf-8"))["entries"][0]["file"]).unlink()
        client, _, _ = self.catalog_client(0, cards=dated_cards(12))
        client.transport = offline
        self.assertFalse(self.run_lib(client)["cards_complete"])

    def test_incremental_run_fetches_only_new_and_changed(self):
        client, calls, details = self.catalog_client(0, cards=dated_cards(5))
        self.run_lib(client)
        cards = dated_cards(6)
        cards[1] = {**cards[1], "cardHash": "h9"}
        client, calls, details = self.catalog_client(0, cards=cards)
        transport = client.transport
        client.transport = lambda url, headers: (lambda r: (r[0], r[1], r[2].replace(b'"h1"', b'"h9"')
                                                            if b"2040060001" in r[2] and "CardInfo" in url else r[2]))(
            transport(url, headers))
        result = self.run_lib(client)
        self.assertEqual(sorted(details), ["2040060001", "2040060005"])
        self.assertEqual((result["added"], result["changed"]), (["2040060005"], ["2040060001"]))
        self.assertEqual(sum("idolInfo" in url for url in calls), 1)

    def test_slow_items_do_not_block_images_or_details(self):
        import threading
        from tools import ui_game_assets_fetch as fetch
        from tools import ui_game_assets as assets
        client, _, details = self.catalog_client(1)
        release = threading.Event()
        events = []

        def slow_items(worker):
            worker.on_item()
            if not release.wait(5):
                raise AssertionError("card downloads waited for optional items")
            return [{"status": "downloaded"}]

        def progress(event):
            events.append(event)
            if event["phase"] == "items":
                release.set()

        with mock.patch.object(fetch, "fetch_enza", slow_items), \
                mock.patch.object(update, "refresh_icons", return_value={"downloaded": 1}), \
                mock.patch.object(assets, "refresh_item_images") as publish_items, \
                mock.patch.object(update, "sync_host_assets") as sync:
            result = self.run_lib(client, with_icons=True, progress=progress)
        self.assertTrue(result["complete"])
        self.assertEqual(len(details), 1)
        items = next(e for e in events if e["phase"] == "items")
        self.assertTrue(items["icons_ready"])
        self.assertEqual(items["updated_cards"], 1)
        publish_items.assert_called_once()
        sync.assert_called_once_with(assets.OUT_DIR, include_cards=False)

    def test_item_timeout_leaves_the_card_library_usable(self):
        from tools import ui_game_assets_fetch as fetch
        client, _, details = self.catalog_client(1)
        with mock.patch.object(fetch, "fetch_enza", side_effect=TimeoutError("Enza timed out")), \
                mock.patch.object(update, "refresh_icons", return_value={"downloaded": 1}):
            result = self.run_lib(client, with_icons=True)
        self.assertTrue(result["cards_complete"] and result["icons_ready"])
        self.assertEqual(len(details), 1)
        self.assertEqual(result["icons"]["items_failed"], 1)

    def test_catalog_lists_are_reused_by_the_icon_step(self):
        from tools import ui_game_assets_fetch as fetch
        client, calls, _ = self.catalog_client(2)
        seen = {}
        def fake_refresh(lists=None, on_icons=None, should_stop=None, **_):
            seen["lists"] = sorted(map(str, lists))
            on_icons(1, 2)
            on_icons(2, 2)
            return {"present": 0, "downloaded": 2, "cards": 2, "failed": [], "stopped": None}
        progress = []
        with mock.patch.object(update, "refresh_icons", side_effect=fake_refresh):
            result = self.run_lib(client, with_icons=True, progress=progress.append)
        self.assertEqual(seen["lists"], ["1", "idolList"])
        icons = [row for row in progress if row["phase"] == "icons"]
        self.assertEqual((icons[-1]["updated_icons"], icons[-1]["total_icons"]), (2, 2))
        self.assertTrue(all(row["icons_ready"] for row in progress if row["phase"] == "rest"))
        self.assertTrue(result["icons_ready"])


if __name__ == "__main__":
    unittest.main()
