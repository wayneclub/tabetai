"""Favorites go to a named Google Maps list in one batch, and the report says what the list shows.

The real tab script runs in Node against a stand-in for Google. Nothing here reaches the network.
"""
import argparse
import io
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tabetai.application.workspace.maps_save import maps_save
from tabetai.domain.maps_save import match, report

SECRET = "SECRETtokenSECRETtoken"
MAIN = {"name": "架空亭 本店", "feature": "0x60188bef15f63c2f:0x8256cf183245f561", "lat": 35.67143, "lng": 139.7611,
        "address": "東京都中央区銀座6丁目3−7", "telephone": "03-1234-5678"}
SISTER = {"name": "架空亭 No.9", "feature": "0x60188bcbd7f8359d:0x93994974166e8d6", "lat": 35.67137, "lng": 139.76113,
          "address": "東京都中央区銀座6丁目3−7 見本ビル 9F", "telephone": "03-1234-9999"}
SUSHI = {"name": "見本鮨", "feature": "0x60188be5bfbdbc55:0x0ea447f83d867065", "lat": 35.6727, "lng": 139.764,
         "address": "東京都中央区銀座4丁目2−15", "telephone": "03-2222-3333"}


def favorite(place, **more):
    return {"name": place["name"], "place": {
        "name": place["name"], "address": place["address"], "telephone": place["telephone"],
        "geo": {"lat": place["lat"], "lng": place["lng"]}}, **more}


FAVORITES = [favorite(MAIN), favorite(SUSHI)]

HARNESS = r"""
const g = JSON.parse(process.argv[2]);
const seen = [];
const ok = (data) => ({ status: 200, body: ")]}'\n" + JSON.stringify(data) });
const signed = (n) => BigInt.asIntN(64, BigInt(n)).toString();
const row = (id) => [null, [null, null, null, null, null, [null, null, 1, 2], ['1', signed(id)]], 'x'];
const items = g.items.map((x) => x);
let reads = 0;
function answer(url) {
  const pb = url.searchParams.get('pb') || '';
  if (url.pathname === '/maps') {
    const table = Array(40).fill(null);
    if (g.signed_in) for (let i = 20; i < 36; i += 1) table[i] = `SECRETtokenSECRETtoken${i}:1790000000000`;
    const options = [null, 'build', null, ['/search?authuser=1&hl=zh-TW&gl=tw']];
    options[28] = table;
    if (g.changed) return { status: 200, body: '<html></html>' };
    return { status: 200, body: `var kEI='SECRETkei';window.APP_OPTIONS=${JSON.stringify(options)};window.APP_INITIALIZATION_STATE=1` };
  }
  if (url.pathname === '/locationhistory/preview/mas') {
    const data = []; data[29] = [null, null, null, g.lists.map(([id, kind, name]) => {
      const r = [[id, kind, [[1]]]]; r[4] = name; r[12] = items.length; return r; })];
    return ok(data);
  }
  if (url.pathname === '/maps/preview/entitylist/getlist') {
    reads += 1;
    const shown = reads > g.lag ? items : g.items;
    const id = pb.match(/!1m\d+!1s([^!]+)/)[1];
    const record = [[id]]; record[4] = g.lists.find((l) => l[0] === id)[2]; record[8] = shown.map(row);
    record[12] = shown.length + (g.hidden || 0);
    return ok([record]);
  }
  if (url.pathname === '/search') {
    const q = url.searchParams.get('q');
    return ok([[q, (g.places[q] || []).map((p) => {
      const r = []; r[9] = [null, null, p.lat, p.lng]; r[10] = p.feature; r[11] = p.name; r[39] = p.address;
      r[178] = [[p.telephone]]; const w = []; w[14] = r; return w; })]]);
  }
  if (url.pathname === '/maps/preview/entitylist/createitem') {
    const [, hi, lo] = pb.match(/!7m2!1y(\d+)!2y(\d+)/);
    seen.push({ token: pb.match(/token(\d+):/)[1], authuser: url.searchParams.get('authuser'),
      list: pb.match(/^!1m\d+!1s([^!]+)/)[1], name: Buffer.from(pb.match(/!3z([\w-]+)/)[1], 'base64url').toString() });
    if (g.captcha === seen.length) return { status: 200, body: '', url: 'https://www.google.com/sorry/index' };
    if (Number(seen.at(-1).token) !== g.token) return { status: 400, body: '<html>' };
    if ((g.refuse || []).includes(lo)) return { status: 400, body: '<html>' };
    if (!(g.ignore || []).includes(lo)) items.push(lo);
    return ok([]);
  }
  throw new Error('unexpected ' + url.pathname);
}
globalThis.window = globalThis;
globalThis.location = { origin: g.origin || 'https://www.google.com', pathname: '/maps/@1,2,3z', assign: () => {} };
globalThis.setTimeout = (done) => { queueMicrotask(done); return 0; };
globalThis.fetch = async (url) => { const a = answer(new URL(url));
  return { status: a.status, url: a.url || String(url), text: async () => a.body }; };
(async () => {
  const out = [];
  for (const script of g.scripts) out.push(await (0, eval)(script));
  console.log(JSON.stringify({ out, seen, reads }));
})();
"""


def google(scripts, **state):
    state = {"signed_in": True, "lists": [["L1", 1, "東京美食"], ["W", 3, "想去的地點"]], "items": [], "token": 28, "lag": 0,
             "places": {MAIN["name"]: [MAIN, SISTER], SUSHI["name"]: [SUSHI]}, "scripts": scripts, **state}
    done = subprocess.run(["node", "-e", HARNESS, "x", json.dumps(state)], capture_output=True, text=True, timeout=30)
    if done.returncode:
        raise AssertionError(done.stderr[-2000:])
    return json.loads(done.stdout)


def step(result=None, favs=None, **options):
    args = argparse.Namespace(**{"list": "東京美食", "index": None, "pick": None, "result": None, **options})
    if result is None:
        return maps_save(args, FAVORITES if favs is None else favs)
    args.result = "-"
    with patch("sys.stdin", io.StringIO(result)):
        return maps_save(args, FAVORITES if favs is None else favs)


def lo(place):
    return str(int(place["feature"].split(":")[1], 16))


def whole_run(favs=None, picks=None, name="東京美食", **state):
    """The three calls and two scripts of a real batch. Returns the question, the report and what Google saw."""
    first = step(favs=favs, list=name)["script"]
    question = step(google([first], **state)["out"][0], favs=favs, list=name, pick=picks)
    ran = google([first, question["script"]], **state)
    return question, step(ran["out"][1], favs=favs, list=name), ran


@unittest.skipUnless(shutil.which("node"), "needs Node to run the tab script")
class BatchSaveTest(unittest.TestCase):
    def test_a_batch_is_confirmed_saved_and_read_back(self):
        question, done, ran = whole_run()
        self.assertEqual((question["list"], question["count_now"]), ("東京美食", 0))
        self.assertEqual([x["name"] for x in question["save"]], ["架空亭 本店", "見本鮨"])
        self.assertEqual(done["saved"], ["架空亭 本店", "見本鮨"])
        self.assertEqual((done["count_before"], done["count_after"], done["complete"]), (0, 2, True))
        self.assertTrue(done["count_matches"])
        self.assertEqual({x["list"] for x in ran["seen"]}, {"L1"})
        self.assertEqual([x["name"] for x in ran["seen"]], ["架空亭 本店", "見本鮨"])
        self.assertEqual({x["authuser"] for x in ran["seen"]}, {"1"})

    def test_checking_saves_nothing(self):
        ran = google([step()["script"]])
        self.assertEqual(ran["seen"], [])

    def test_session_values_never_leave_the_tab(self):
        for state in ({}, {"token": 99}, {"captcha": 1}, {"changed": True}):
            first = step()["script"]
            ran = google([first], **state)["out"]
            if "error" not in json.loads(ran[0]):
                ran += google([first, step(ran[0])["script"]], **state)["out"]
            for answer in ran:
                self.assertNotIn("SECRET", answer)
                self.assertNotIn("L1", answer)
                self.assertNotIn("createitem", answer)

    def test_the_save_token_may_move_between_builds(self):
        _, done, ran = whole_run(token=30)
        self.assertTrue(done["complete"])
        self.assertEqual([x["token"] for x in ran["seen"]][-2:], ["30", "30"])

    def test_a_refused_batch_is_reported_as_failed(self):
        _, done, ran = whole_run(token=99)
        self.assertFalse(done["complete"])
        self.assertEqual(done["saved"], [])
        self.assertEqual([x["reason"] for x in done["failed"]],
                         ["Google refused it", "not tried, because Google refused the places before it"])
        self.assertLessEqual(len(ran["seen"]), 9)

    def test_one_refused_place_does_not_stop_the_others(self):
        sister = {"places": {MAIN["name"]: [MAIN, SISTER], SUSHI["name"]: [SUSHI], SISTER["name"]: [MAIN, SISTER]}}
        _, done, _ = whole_run(favs=[favorite(SUSHI), favorite(MAIN), favorite(SISTER)], refuse=[lo(MAIN)], **sister)
        self.assertEqual(done["saved"], ["見本鮨", "架空亭 No.9"])
        self.assertEqual([x["name"] for x in done["failed"]], ["架空亭 本店"])

    def test_accepted_but_absent_from_the_list_is_not_a_success(self):
        _, done, _ = whole_run(ignore=[lo(SUSHI)])
        self.assertEqual(done["saved"], ["架空亭 本店"])
        self.assertEqual(done["failed"], [{"name": "見本鮨", "reason": "Google accepted it, but the list does not show it"}])

    def test_a_partly_read_list_proves_nothing_missing(self):
        _, done, _ = whole_run(ignore=[lo(SUSHI)], hidden=3)
        self.assertIn("unknown", done["failed"][0]["reason"])

    def test_a_late_list_is_read_again(self):
        _, done, ran = whole_run(lag=4)
        self.assertTrue(done["complete"])
        self.assertGreater(ran["reads"], 4)

    def test_a_human_check_stops_the_batch_at_once(self):
        _, done, ran = whole_run(captcha=1)
        self.assertEqual(len(ran["seen"]), 1)
        self.assertEqual([x["reason"] for x in done["failed"]], [
            "Google asked for a human check", "not tried, because Google refused the places before it"])

    def test_a_place_already_there_is_not_sent_again(self):
        question, done, ran = whole_run(items=[lo(MAIN)])
        self.assertEqual(question["already_in_list"], ["架空亭 本店"])
        self.assertEqual([x["name"] for x in ran["seen"]], ["見本鮨"])
        self.assertEqual((done["count_before"], done["count_after"]), (1, 2))

    def test_the_built_in_list_is_found_under_its_name_in_another_language(self):
        question, _, ran = whole_run(name="Want to go")
        self.assertEqual(question["list"], "想去的地點")
        self.assertEqual({x["list"] for x in ran["seen"]}, {"W"})

    def test_a_wrong_or_repeated_list_name_stops_before_any_save(self):
        first = step(list="大阪")["script"]
        stopped = step(google([first])["out"][0], list="大阪")
        self.assertEqual(stopped["reason"], "list_not_found")
        self.assertEqual([x["name"] for x in stopped["lists"]], ["東京美食", "想去的地點"])
        twice = google([step()["script"]], lists=[["A", 1, "東京美食"], ["B", 1, "東京美食"]])["out"][0]
        self.assertEqual(step(twice)["reason"], "same_name_lists")

    def test_signed_out_changed_and_foreign_pages_are_named(self):
        script = step()["script"]
        for state, reason in (({"signed_in": False}, "signed_out"), ({"changed": True}, "page_changed"),
                              ({"origin": "https://example.com"}, "not_maps")):
            stopped = step(google([script], **state)["out"][0])
            self.assertEqual((stopped["step"], stopped["reason"]), ("stopped", reason))
            self.assertNotIn("script", stopped)

    def test_a_reloaded_tab_starts_again(self):
        question = step(google([step()["script"]])["out"][0])
        self.assertEqual(step(google([question["script"]])["out"][0])["reason"], "page_reloaded")

    def test_places_left_out_stay_in_the_final_report(self):
        lost = {"name": "消えた店", "place": {"name": "消えた店", "geo": {"lat": 35.6, "lng": 139.7}}}
        question, done, _ = whole_run(favs=[*FAVORITES, lost])
        self.assertEqual([x["name"] for x in question["not_found"]], ["消えた店"])
        self.assertEqual(done["failed"], [{"name": "消えた店", "reason": "not found on Google Maps"}])
        self.assertFalse(done["complete"])


class MatchTest(unittest.TestCase):
    def test_a_sister_shop_at_the_same_door_is_never_saved_instead(self):
        self.assertEqual(match(favorite(MAIN), [SISTER, MAIN]), ("found", [MAIN]))
        self.assertNotEqual(match(favorite(MAIN), [SISTER])[0], "found")

    def test_an_unsure_place_needs_the_users_choice(self):
        vague = {"name": "架空亭", "place": {"name": "架空亭", "address": "東京都中央区銀座6-3-7"}}
        answer = json.dumps({"step": "check", "list": "東京美食", "count": 0, "places": [
            {"index": 1, "candidates": [{**MAIN, "in_list": False}, {**SISTER, "in_list": False}]}]})
        asked = step(answer, favs=[vague])
        self.assertNotIn("script", asked)
        self.assertEqual([x["choice"] for x in asked["unsure"][0]["choices"]], [1, 2])
        self.assertEqual([x["name"] for x in step(answer, favs=[vague], pick=["1=2"])["save"]], ["架空亭 No.9"])

    def test_starred_places_and_unknown_favorites_are_refused(self):
        self.assertEqual(step(list="已加星號的地點")["reason"], "starred_unsupported")
        with self.assertRaisesRegex(ValueError, "no favorite 9"):
            step(index=[9])
        with self.assertRaisesRegex(ValueError, "JSON answer"):
            step("not json")

    def test_a_number_that_does_not_add_up_is_flagged(self):
        done = report({"list": "x", "before": 3, "after": 3, "whole": True, "places": [
            {"index": 1, "name": "a", "sent": "accepted", "in_list": True}]})
        self.assertFalse(done["count_matches"])


if __name__ == "__main__":
    unittest.main()
