"""Only private, synthetic temporary runs participate in retention tests."""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image

from tabetai.application import menu_muse_retention as retention
from tabetai.application.menu_muse_cache import MenuMuseCache
from tabetai.application.menu_muse_workflow import prepare,continuation,finish,finish_translations
from tabetai.cli import main


def image(color):
    output=io.BytesIO()
    Image.new("RGB",(80,48),color).save(output,format="PNG")
    return output.getvalue()


def original(asset,name="Fixture original",locale="en"):
    return {"name_original":name,"name_translation":None,"category_original":None,
        "price_status":"amount","amount_display":"100","currency_display":None,
        "price_display":"100","variant_original":None,"notes_original":[],"dietary":[],
        "source_locale":locale,"sources":[{"asset_id":asset,"page":1}]}


def reading(task,rows,status="complete"):
    refs=sorted(set((r["asset_id"],r["page"]) for item in rows for r in item["sources"]))
    return {"schema_version":1,"request":task["request"],"status":status,
        "inspected_pages":[{"asset_id":a,"page":p} for a,p in refs],
        "unresolved":[] if status=="complete" else ["visual review incomplete"],"items":rows}


@unittest.skipUnless(retention._supported(),"requires fd-relative private retention")
class RetentionTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve()
        self.now=1_800_000_000
        clock=patch.object(retention.time,"time",side_effect=lambda:self.now)
        clock.start();self.addCleanup(clock.stop)
        env=patch.dict(os.environ,{"TABETAI_CACHE_DIR":str(self.root/"cache")},clear=False)
        env.start();self.addCleanup(env.stop)
        os.environ.pop("TABETAI_NO_CACHE",None)
        self.cache=MenuMuseCache(self.root/"local-cache",clock=lambda:self.now)
        self.summary=self.root/"summary.json"
        self.urls=[f"https://authored.invalid/menu-{n}.png" for n in range(1,9)]
        self.data={url:image((n*23,n*17,n*11)) for n,url in enumerate(self.urls,1)}
        self.write_summary()

    def write_summary(self,n=1,*,native=False):
        row={"rank":1,"name":"Fixture","provider":"inline","market":"TW","url":"https://inline.app/shop/fixture",
             "place":{"id":"fictional"},"menu_status":"complete","menu_photos":self.urls[:n]}
        if native:
            row.update(menu_items=[{"name":"Fixture native","source_locale":"en"}],menu_checked_at=self.now,
                       menu_source_locale="en")
        self.summary.write_text(json.dumps({"restaurants":[row]}))

    def task(self,n=1,*,lang="en",cache=None,native=False):
        self.write_summary(n,native=native)
        return prepare(self.summary,1,lang,fetch=lambda url,row:self.data[url],cache=cache or self.cache)

    def marker(self,run):
        return json.loads((Path(run)/retention.RUN_MARKER).read_text())

    def tiles(self,run):
        return sorted((Path(run)/"assets").glob("asset-*.png"))

    def mature(self,run):
        terminal=self.marker(run)["terminal_at"]
        self.assertIsNotNone(terminal)
        self.now=max(self.now,terminal+retention.GRACE_SECONDS)

    def complete(self,n=1):
        task=self.task(n);self.assertEqual(task["status"],"review_required")
        initial=task
        while task["continuation"]:
            task=continuation(task["run"],task["continuation"],cache=self.cache)
        result=finish(initial["run"],reading(initial,[original(f"s{k}") for k in range(1,n+1)]),cache=self.cache)
        self.assertEqual(result["status"],"validated");self.assertTrue(result["complete"])
        run=Path(result["run"]);self.assertEqual(run.parent.name,retention.NAMESPACE)
        self.assertIsNotNone(self.marker(run)["terminal_at"])
        return run,initial

    def cli(self,args,payload=None,*,error=False):
        output=io.StringIO()
        stdin=io.TextIOWrapper(io.BytesIO(json.dumps(payload).encode("utf-8"))) if payload is not None else io.StringIO("")
        with contextlib.redirect_stdout(output),patch("sys.stdin",stdin):
            if error:
                with self.assertRaises(SystemExit) as caught:main(args)
                self.assertEqual(caught.exception.code,1)
            else:main(args)
        return json.loads(output.getvalue())

    def test_actual_cli_prepare_save_translation_dry_run_apply_and_restart(self):
        with patch("tabetai.cli._selected_menu_detail",return_value={
                    "menu_status":"complete","menu_photos":[self.urls[0]]}),\
             patch("tabetai.providers.transport.plain.fetch_menu_asset_response",return_value={
                    "status":200,"data":self.data[self.urls[0]],"exact_url":True}),\
             patch("tabetai.providers.transport.plain.fetch_menu_asset",side_effect=AssertionError("unexpected byte fetch")):
            task=self.cli(["menu-prepare","--summary",str(self.summary),"--index","1","--lang","en"])
        self.assertEqual(task["status"],"review_required")
        run=Path(task["run"]);self.assertEqual(run.parent.name,retention.NAMESPACE)
        self.assertEqual(Path(task["assets"][0]["path"]).parent,run/"assets")
        self.assertTrue(Path(task["assets"][0]["path"]).is_file())
        self.assertFalse((run/"source").exists())
        submitted=reading(task,[original("s1","架空料理","ja")])
        pending=self.cli(["menu-save","--run",str(run),"--brief"],submitted)
        self.assertEqual(pending["status"],"translation_required")
        self.assertIsNone(self.marker(run)["terminal_at"])
        final=self.cli(["menu-save","--run",str(run),"--translations","--brief"],
            {key:"Translated fixture" for key in pending["translation_pending"]})
        self.assertEqual(final["status"],"validated")
        files=self.tiles(run);self.assertTrue(files)
        total=sum(f.stat().st_size for f in files)
        protected={p:p.read_bytes() for p in [run/"request.json",run/"result.json",
            run/"translation-pending.json",run/"assets"/"manifest.json",self.summary]}
        unknown=run/"assets"/"asset-9999.png";unknown.write_bytes(image("purple"))
        original_file=self.root/"original.png";original_file.write_bytes(image("blue"))
        legacy=self.root/"menu-muse-legacy";legacy.mkdir();legacy_file=legacy/"asset-0001.png";legacy_file.write_bytes(image("red"))
        grace=self.cli(["menu-prune-generated","--parent",str(self.root),"--apply"])
        self.assertEqual(grace["eligible_files"],0);self.assertEqual(grace["skipped"]["grace"],1)
        self.mature(run)
        before=(run/retention.RUN_MARKER).read_bytes()
        preview=self.cli(["menu-prune-generated","--parent",str(self.root)])
        self.assertEqual(preview["status"],"dry_run");self.assertEqual(preview["eligible_bytes"],total)
        self.assertEqual(preview["reclaimed_files"],0);self.assertEqual((run/retention.RUN_MARKER).read_bytes(),before)
        self.assertTrue(all(f.exists() for f in files))
        applied=self.cli(["menu-prune-generated","--run",str(run),"--apply"])
        self.assertEqual(applied["reclaimed_files"],len(files));self.assertEqual(applied["reclaimed_bytes"],total)
        self.assertTrue(all(not f.exists() for f in files))
        self.assertEqual(self.marker(run)["reclaim_state"],"reclaimed")
        self.assertTrue(unknown.exists());self.assertTrue(original_file.exists());self.assertTrue(legacy_file.exists())
        for p,body in protected.items():self.assertEqual(p.read_bytes(),body)
        self.assertIn("restart with menu-prepare",str(self.cli(["menu-save","--run",str(run)],submitted,error=True)))
        self.assertIn("restart with menu-prepare",str(self.cli(["menu-prepare","--run",str(run),"--continue","{}"],error=True)))
        self.assertEqual(self.cli(["menu-prune-generated","--run",str(run),"--apply"])["reclaimed_files"],0)

    def test_active_multibatch_and_partial_review_stay_protected(self):
        task=self.task(7);run=Path(task["run"]);self.assertTrue(task["continuation"])
        files=self.tiles(run);self.assertEqual(len(files),7)
        self.now+=2*retention.GRACE_SECONDS
        self.assertEqual(retention.prune_generated(run=run,apply=True)["skipped"]["active_or_partial"],1)
        partial=finish(run,reading(task,[original("s1")],"partial"),cache=self.cache)
        self.assertFalse(partial["complete"]);self.assertIsNone(self.marker(run)["terminal_at"])
        self.assertEqual(retention.prune_generated(run=run,apply=True)["reclaimed_files"],0)
        self.assertTrue(all(f.exists() for f in files))
        last=continuation(run,task["continuation"],cache=self.cache)
        self.assertIsNone(last["continuation"])
        self.assertIsNone(self.marker(run)["terminal_at"])
        final=finish(run,reading(task,[original(f"s{k}") for k in range(1,8)]),cache=self.cache)
        self.assertTrue(final["complete"]);self.mature(run)
        self.assertEqual(retention.prune_generated(run=run,apply=True)["reclaimed_files"],7)

    def test_translation_batches_and_failed_response_do_not_mark_terminal(self):
        task=self.task();run=Path(task["run"])
        payload=reading(task,[original("s1",f"架空{n} "+"漢"*900,"ja") for n in range(20)])
        pending=finish(run,payload,cache=self.cache);self.assertEqual(pending["status"],"translation_required")
        self.now+=2*retention.GRACE_SECONDS
        self.assertEqual(retention.prune_generated(run=run,apply=True)["skipped"]["active_or_partial"],1)
        with self.assertRaises(ValueError):finish_translations(run,{},cache=self.cache)
        self.assertIsNone(self.marker(run)["terminal_at"])
        iterations=0
        while pending["status"]=="translation_required":
            answers={key:"Localized "+key for key in pending["translation_pending"]}
            pending=finish_translations(run,answers,cache=self.cache);iterations+=1
            if pending["status"]=="translation_required":
                self.assertIsNone(self.marker(run)["terminal_at"])
                self.assertEqual(retention.prune_generated(run=run,apply=True)["reclaimed_files"],0)
        self.assertGreater(iterations,1);self.mature(run)
        self.assertEqual(retention.prune_generated(run=run,apply=True)["reclaimed_files"],1)

    def test_full_cache_hit_and_native_terminal_do_not_invent_continuation(self):
        run,_=self.complete()
        hit=self.task();hitrun=Path(hit["run"])
        self.assertIn(hit["status"],("cache_hit","validated"))
        self.assertNotIn("assets",hit);self.assertIsNotNone(self.marker(hitrun)["terminal_at"])
        native=self.task(native=True);native_run=Path(native["run"])
        self.assertEqual(native["status"],"native")
        self.assertIsNone(self.marker(native_run)["assets"]);self.mature(native_run)
        self.assertEqual(retention.prune_generated(run=native_run,apply=True)["skipped"]["no_visual_assets"],1)
        self.mature(hitrun)
        self.assertEqual(retention.prune_generated(run=hitrun,apply=True)["reclaimed_files"],len(self.marker(hitrun)["assets"]["tiles"]))
        self.assertTrue((run/"result.json").exists());self.assertTrue((native_run/"result.json").exists())

    def test_legacy_run_remains_usable_unmarked_and_unpruned(self):
        task=self.task();owned=Path(task["run"])
        legacy=self.root/"menu-muse-legacy"
        legacy.mkdir()
        shutil.copy2(owned/"request.json",legacy/"request.json")
        shutil.copytree(owned/"assets",legacy/"assets")
        final=finish(legacy,reading(task,[original("s1")]),cache=self.cache)
        self.assertEqual(final["status"],"validated")
        self.assertFalse((legacy/retention.RUN_MARKER).exists())
        self.now+=2*retention.GRACE_SECONDS
        self.assertEqual(retention.prune_generated(run=legacy,apply=True)["skipped"]["unowned"],1)
        retention.prune_generated(parent=self.root,apply=True)
        self.assertTrue(self.tiles(legacy));self.assertTrue((legacy/"result.json").exists())

    def test_no_cache_maintenance_does_not_open_namespace(self):
        with patch.dict(os.environ,{"TABETAI_NO_CACHE":"1"}):
            disabled=MenuMuseCache(self.root/"disabled",enabled=False,clock=lambda:self.now)
            task=self.task(cache=disabled);run=Path(task["run"])
            final=finish(run,reading(task,[original("s1")]),cache=disabled)
            self.assertTrue(final["complete"]);self.mature(run)
            with patch.object(retention,"_namespace",side_effect=AssertionError("maintenance opened namespace")):
                report=self.cli(["menu-prune-generated","--parent",str(self.root),"--apply"])
            self.assertEqual(report["status"],"disabled")
            self.assertFalse(disabled.directory.exists());self.assertTrue(self.tiles(run))

    def test_symlink_hardlink_replacement_manifest_and_result_never_reclaimed(self):
        for tamper in ("symlink","hardlink","replacement","content","manifest","result","pending","owner"):
            with self.subTest(tamper=tamper):
                # Distinct source pixel digest prevents cache-hit coalescing.
                self.data[self.urls[0]]=image((len(tamper)*7,self.now%251,43))
                run,_=self.complete();self.mature(run)
                tile=self.tiles(run)[0];raw=tile.read_bytes()
                outside=self.root/("outside-"+tamper);outside.write_bytes(b"unrelated")
                if tamper=="symlink":
                    tile.unlink();tile.symlink_to(outside)
                elif tamper=="hardlink":
                    outside.unlink();os.link(tile,outside)
                elif tamper=="replacement":
                    replacement=tile.with_name("replacement.tmp");replacement.write_bytes(raw);replacement.chmod(0o600)
                    replacement.replace(tile)
                elif tamper=="content":
                    tile.write_bytes(raw[:-1]+bytes([raw[-1]^1]))
                elif tamper=="manifest":
                    manifest=run/"assets"/"manifest.json";manifest.write_bytes(manifest.read_bytes()+b" ")
                elif tamper=="result":
                    result=run/"result.json";result.write_bytes(result.read_bytes()+b" ")
                elif tamper=="pending":
                    (run/"translation-pending.json").write_text('{"fixture":"pending"}')
                else:
                    marker=run/retention.RUN_MARKER;marker.unlink();marker.symlink_to(outside)
                report=retention.prune_generated(run=run,apply=True)
                self.assertEqual(report["reclaimed_files"],0,tamper)
                self.assertTrue(tile.exists());self.assertTrue(outside.exists())

    def test_busy_lock_and_interrupted_apply_exact_resumption(self):
        run,_=self.complete(2);self.mature(run);files=self.tiles(run)
        with retention.owned_run(run,"prepare"):
            report=retention.prune_generated(run=run,apply=True)
            self.assertEqual(report["skipped"]["busy"],1)
        real=retention._unlink_tile;count=0
        def interrupted(fd,name,info):
            nonlocal count
            count+=1
            if count==2:raise OSError("fixture interruption")
            return real(fd,name,info)
        with patch.object(retention,"_unlink_tile",side_effect=interrupted):
            report=retention.prune_generated(run=run,apply=True)
        self.assertEqual(report["reclaimed_files"],1);self.assertEqual(self.marker(run)["reclaim_state"],"reclaiming")
        with self.assertRaisesRegex(ValueError,"restart with menu-prepare"):
            continuation(run,"{}",cache=self.cache)
        self.assertEqual(retention.prune_generated(run=run)["eligible_files"],1)
        report=retention.prune_generated(run=run,apply=True)
        self.assertEqual(report["reclaimed_files"],1);self.assertEqual(self.marker(run)["reclaim_state"],"reclaimed")
        self.assertFalse(any(f.exists() for f in files));self.assertTrue((run/"result.json").exists())

    def test_marker_write_failure_preserves_result_and_protects_tiles(self):
        task=self.task();run=Path(task["run"]);replace=retention._replace_marker
        def fail_terminal(fd,new,old):
            if new["terminal_at"] is not None:raise OSError("fixture marker write failure")
            return replace(fd,new,old)
        with patch.object(retention,"_replace_marker",side_effect=fail_terminal):
            result=finish(run,reading(task,[original("s1")]),cache=self.cache)
        self.assertEqual(result["status"],"validated");self.assertTrue((run/"result.json").exists())
        self.assertIsNone(self.marker(run)["terminal_at"])
        self.now+=2*retention.GRACE_SECONDS
        self.assertEqual(retention.prune_generated(run=run,apply=True)["reclaimed_files"],0)
        self.assertTrue(self.tiles(run))

    def test_bounded_parent_scan_explicit_run_and_unowned_namespace_fallback(self):
        for _ in range(retention.MAX_SCAN_RUNS+1):retention.create_owned_run(self.root)
        run,_=self.complete();self.mature(run)
        report=retention.prune_generated(parent=self.root)
        self.assertLessEqual(report["scanned"],retention.MAX_SCAN_RUNS);self.assertTrue(report["scan_limited"])
        self.assertEqual(retention.prune_generated(run=run)["eligible_runs"],1)
        with patch.object(retention,"MAX_VERIFY_BYTES",1):
            self.assertEqual(retention.prune_generated(run=run,apply=True)["reclaimed_files"],0)
        unowned=self.root/"separate";unowned.mkdir()
        namespace=unowned/retention.NAMESPACE;namespace.mkdir(mode=0o700)
        sentinel=namespace/"sentinel";sentinel.write_bytes(b"unrelated")
        new=retention.create_owned_run(unowned)
        self.assertEqual(new.parent,unowned);self.assertFalse((new/retention.RUN_MARKER).exists())
        self.assertEqual(retention.prune_generated(parent=unowned,apply=True)["skipped"]["unowned_namespace"],1)
        self.assertEqual(sentinel.read_bytes(),b"unrelated")
        symlink_parent=self.root/"linked";symlink_parent.symlink_to(self.root,target_is_directory=True)
        self.assertEqual(retention.prune_generated(parent=symlink_parent,apply=True)["reclaimed_files"],0)

    def test_source_partial_warning_and_unresolved_translation_are_never_terminal(self):
        self.write_summary(2)
        def one_missing(url,row):
            if url==self.urls[1]:raise OSError("fixture source unavailable")
            return self.data[url]
        task=prepare(self.summary,1,"en",fetch=one_missing,cache=self.cache)
        visual=finish(task["run"],reading(task,[original("s1")]),cache=self.cache)
        self.assertFalse(visual["complete"]);self.assertTrue(visual["warnings"])
        warning=Path(visual["run"])
        self.assertIsNone(self.marker(warning)["terminal_at"])

        self.data[self.urls[0]]=image("orange")
        self.write_summary()
        summary=json.loads(self.summary.read_text());summary["restaurants"][0]["menu_status"]="partial"
        self.summary.write_text(json.dumps(summary))
        task=prepare(self.summary,1,"en",fetch=lambda url,row:self.data[url],cache=self.cache)
        partial=finish(task["run"],reading(task,[original("s1")]),cache=self.cache)
        self.assertTrue(partial["complete"]);self.assertFalse(partial["menu_inventory_complete"])
        inventory=Path(partial["run"]);self.assertIsNone(self.marker(inventory)["terminal_at"])

        self.data[self.urls[0]]=image("cyan")
        task=self.task()
        pending=finish(task["run"],reading(task,[original("s1","架空未訳","ja")]),cache=self.cache)
        unresolved=finish_translations(task["run"],{key:None for key in pending["translation_pending"]},cache=self.cache)
        self.assertFalse(unresolved["localization_complete"]);self.assertTrue(unresolved["translation_unresolved"])
        untranslated=Path(unresolved["run"]);self.assertIsNone(self.marker(untranslated)["terminal_at"])
        self.now+=2*retention.GRACE_SECONDS
        for run in (warning,inventory,untranslated):
            self.assertEqual(retention.prune_generated(run=run,apply=True)["skipped"]["active_or_partial"],1)
            self.assertTrue(self.tiles(run))

    def test_unsupported_fd_platform_keeps_existing_menu_workflow(self):
        with patch.object(os,"supports_dir_fd",set()):
            task=self.task();run=Path(task["run"])
            self.assertEqual(task["status"],"review_required")
            self.assertEqual(run.parent,self.root)
            self.assertFalse((run/retention.RUN_MARKER).exists())
            self.assertFalse((run/"source").exists())
            result=finish(run,reading(task,[original("s1")]),cache=self.cache)
            self.assertEqual(result["status"],"validated")
            self.assertEqual(retention.prune_generated(run=run,apply=True)["status"],"disabled")
            self.assertTrue(self.tiles(run))

    def test_clock_rollback_does_not_strand_active_continuation(self):
        task=self.task(7);run=Path(task["run"]);previous=self.marker(run)["updated_at"]
        self.now=previous-100
        last=continuation(run,task["continuation"],cache=self.cache)
        self.assertIsNone(last["continuation"])
        result=finish(run,reading(task,[original(f"s{k}") for k in range(1,8)]),cache=self.cache)
        self.assertTrue(result["complete"]);self.assertGreaterEqual(self.marker(run)["terminal_at"],previous)
        self.assertEqual(retention.prune_generated(run=run,apply=True)["skipped"]["grace"],1)
        with patch.object(retention,"_supported",return_value=False):
            with self.assertRaisesRegex(ValueError,"restart with menu-prepare"):
                finish(run,reading(task,[original(f"s{k}") for k in range(1,8)]),cache=self.cache)

    def test_stale_translation_reply_does_not_reopen_completed_visual_run(self):
        run,_=self.complete()
        marker=(run/retention.RUN_MARKER).read_bytes()
        records={name:(run/name).read_bytes() for name in ("request.json","result.json","translation-pending.json")}
        cache_before={path:path.read_bytes() for path in (self.root/"local-cache").rglob("*.json")}
        for payload in ({"obsolete":"Stale text"},["malformed"],None):
            with self.assertRaises(ValueError):
                finish_translations(run,payload,cache=self.cache)
            self.assertEqual((run/retention.RUN_MARKER).read_bytes(),marker)
            self.assertEqual({name:(run/name).read_bytes() for name in records},records)
        self.cli(["menu-save","--run",str(run),"--translations","--brief"],
                 payload={"obsolete":"Stale CLI text"},error=True)
        self.assertEqual((run/retention.RUN_MARKER).read_bytes(),marker)
        self.now+=100
        retry=self.cli(["menu-save","--run",str(run),"--translations","--brief"],payload={})
        self.assertTrue(retry["localization_complete"])
        self.assertEqual((run/retention.RUN_MARKER).read_bytes(),marker)
        self.assertEqual({name:(run/name).read_bytes() for name in records},records)
        self.assertEqual({path:path.read_bytes() for path in (self.root/"local-cache").rglob("*.json")},cache_before)
        self.mature(run)
        preview=retention.prune_generated(run=run,apply=False)
        self.assertEqual(preview["eligible_runs"],1)
        self.assertGreater(preview["eligible_files"],0)
        result=json.loads((run/"result.json").read_bytes())
        result["items"][0]["name_translation"]="Different fixture text"
        (run/"result.json").write_text(json.dumps(result))
        with self.assertRaisesRegex(ValueError,"completed menu run changed"):
            finish_translations(run,{},cache=self.cache)
        self.assertEqual((run/retention.RUN_MARKER).read_bytes(),marker)

    def test_reopen_before_grace_extends_terminal_and_clock_rollback_protects(self):
        run,task=self.complete();first=self.marker(run)["terminal_at"]
        self.now=first+100
        result=finish(run,reading(task,[original("s1")]),cache=self.cache)
        self.assertTrue(result["complete"]);second=self.marker(run)["terminal_at"]
        self.assertGreater(second,first)
        self.now=first+retention.GRACE_SECONDS
        self.assertEqual(retention.prune_generated(run=run,apply=True)["skipped"]["grace"],1)
        self.now=first-1
        self.assertEqual(retention.prune_generated(run=run,apply=True)["skipped"]["grace"],1)
        self.assertTrue(self.tiles(run))
