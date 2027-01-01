"""Conditional menu-image refresh, using synthetic local source responses."""

from contextlib import contextmanager, nullcontext
from email.message import Message
import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.application.menu_muse_cache import MenuAsset, MenuMuseCache
from tabetai.application.menu_muse_refresh import MenuImageRefresh
from tabetai.application.menu_muse_workflow import prepare, continuation, finish, finish_translations
from tabetai.ports.menu_asset import InvalidMenuBody, validators
from tabetai.providers.transport import host_turn, plain, web


def image(color):
    out=io.BytesIO()
    Image.new("RGB",(64,48),color).save(out,format="PNG")
    return out.getvalue()


def reading(task, items):
    return {"schema_version":1,"request":task["request"],"status":"complete",
            "inspected_pages":[{"asset_id":asset,"page":1} for asset,price in items],
            "unresolved":[],"items":[{"name_original":"Tea","name_translation":None,
                "source_locale":"en","category_original":None,"price_status":"amount",
                "amount_display":price,"currency_display":None,"price_display":price,
                "variant_original":None,"notes_original":[],"dietary":[],
                "sources":[{"asset_id":asset,"page":1}]} for asset,price in items]}


def reply(status, data=None, *, etag=None, last_modified=None, exact_url=True, no_store=False):
    return {"status":status,"data":data,"etag":etag,"last_modified":last_modified,"exact_url":exact_url,"no_store":no_store}


class ConditionalWorkflowTest(TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.enterContext(patch.dict(os.environ,{"TABETAI_NO_CACHE":"0"}))
        self.now=1000
        self.cache=MenuMuseCache(self.root/"cache",ttl_seconds=10,clock=lambda:self.now)
        self.one="https://example.com/a.png"
        self.two="https://example.com/b.png"
        self.data={self.one:image("white"),self.two:image("black")}
        self.tags={self.one:'"a1"',self.two:'"b1"'}
        self.calls=[]
        self.summary=self.root/"summary.json"
        self.write()

    def write(self, urls=None, **fields):
        self.summary.write_text(json.dumps({"restaurants":[{"rank":1,"provider":"inline",
            "market":"TW","place":{"id":"shop"},"name":"Tea shop","url":"https://inline.app/shop",
            "menu_source_locale":"en","menu_status":"complete","menu_photos":urls or [self.one,self.two],
            **fields}]}))

    def response(self,url,row,conditional):
        self.calls.append((url,dict(conditional)))
        if url not in self.data:
            raise OSError("menu source unavailable")
        tag=self.tags[url]
        if conditional == {"etag":tag}:
            return reply(304,etag=tag)
        return reply(200,self.data[url],etag=tag)

    def prepare(self,fetch_response=None,cache=None):
        return prepare(self.summary,1,"en",fetch=Mock(side_effect=AssertionError("legacy fetch")),
                       fetch_response=fetch_response or self.response,cache=cache or self.cache)

    def seed(self):
        task=self.prepare()
        self.assertEqual(task["status"],"review_required")
        result=finish(task["run"],reading(task,[("s1","100"),("s2","150")]),cache=self.cache)
        self.assertEqual(result["status"],"validated")
        self.calls.clear()
        return task

    def test_200_then_304_reuses_exact_page_descriptor_without_visual_files(self):
        task=self.seed()
        hit=self.prepare()
        self.assertEqual(hit["status"],"cache_hit")
        self.assertTrue(hit["menu_inventory_complete"])
        self.assertEqual(hit["result"]["request"],task["request"])
        self.assertNotIn("assets",hit)
        self.assertEqual(self.calls,[(self.one,{"etag":'"a1"'}),(self.two,{"etag":'"b1"'})])
        run=Path(hit["run"])
        self.assertFalse((run/"source").exists())
        self.assertEqual(list((run/"assets").glob("*.png")),[])
        manifest=json.loads((run/"assets"/"manifest.json").read_text())
        self.assertEqual(manifest["assets"],[])
        descriptors=list(self.cache.directory.rglob("image-*.json"))
        self.assertEqual(len(descriptors),2)
        for path in descriptors:
            descriptor=json.loads(path.read_text())["result"]["descriptor"]
            self.assertEqual(set(descriptor),{"sha256","page_count","page_sha256","conditional"})

    def test_mixed_304_and_changed_200_only_requires_changed_page(self):
        self.seed()
        self.data[self.two]=image("blue")
        self.tags[self.two]='"b2"'
        task=self.prepare()
        self.assertEqual(task["status"],"review_required")
        self.assertEqual([p["asset_id"] for p in task["known_pages"]],["s1"])
        self.assertEqual(len(task["assets"]),1)
        result=finish(task["run"],reading(task,[("s2","200")]),cache=self.cache)
        self.assertEqual([i["amount_display"] for i in result["result"]["items"]],["100","200"])
        self.calls.clear()
        self.assertEqual(self.prepare()["status"],"cache_hit")
        self.assertEqual(self.calls[-1],(self.two,{"etag":'"b2"'}))

    def test_redirect_or_mismatched_304_retries_once_without_validator(self):
        self.seed()
        def redirected(url,row,conditional):
            self.calls.append((url,dict(conditional)))
            if conditional:
                return reply(304,etag='"not-the-tag"',exact_url=False)
            return reply(200,self.data[url],etag=self.tags[url])
        result=self.prepare(redirected)
        self.assertEqual(result["status"],"cache_hit")
        self.assertEqual(self.calls,[(self.one,{"etag":'"a1"'}),(self.one,{}),
                                     (self.two,{"etag":'"b1"'}),(self.two,{})])

    def test_invalid_or_missing_prior_descriptor_does_not_reuse_unsolicited_304(self):
        self.seed()
        for path in self.cache.directory.rglob("image-*.json"):
            raw=json.loads(path.read_text())
            raw["result"]["descriptor"]["page_sha256"]=["bad"]
            path.write_text(json.dumps(raw))
        def unsolicited(url,row,conditional):
            self.calls.append((url,dict(conditional)))
            if len(self.calls)==1:
                return reply(304,etag=self.tags[url])
            return reply(200,self.data[url],etag=self.tags[url])
        result=self.prepare(unsolicited)
        self.assertEqual(result["status"],"cache_hit")
        self.assertEqual(self.calls,[(self.one,{}),(self.one,{}),(self.two,{})])

    def test_no_cache_or_expired_page_never_sends_validator(self):
        self.seed()
        with patch.dict(os.environ,{"TABETAI_NO_CACHE":"1"}):
            task=self.prepare()
        self.assertEqual(task["status"],"review_required")
        self.assertEqual(self.calls,[(self.one,{}),(self.two,{})])
        self.calls.clear()
        self.now+=11
        task=self.prepare()
        self.assertEqual(task["status"],"review_required")
        self.assertEqual(self.calls,[(self.one,{}),(self.two,{})])

    def test_missing_cached_page_never_sends_validator_even_with_fresh_descriptor(self):
        self.seed()
        for path in self.cache.directory.rglob("page-*.json"):
            path.unlink()
        self.prepare()
        self.assertEqual(self.calls,[(self.one,{}),(self.two,{})])

    def test_changed_url_and_attribution_use_no_old_validator(self):
        self.seed()
        replacement="https://example.com/new.png"
        self.data[replacement]=self.data[self.one]
        self.tags[replacement]='"a1"'
        self.write([replacement,self.two],menu_asset_sources={
            self.two:{"provider":"official","branch_url":"https://example.com/another-menu"}})
        result=self.prepare()
        self.assertEqual(result["status"],"review_required")
        self.assertEqual(result["request"]["assets"][0]["source_url"],replacement)
        self.assertEqual([page["asset_id"] for page in result["known_pages"]],["s1"])
        self.assertEqual([region["asset_id"] for asset in result["assets"] for region in asset["regions"]],["s2"])
        self.assertEqual(self.calls,[(replacement,{}),(self.two,{})])

    def test_failed_asset_while_other_304_has_partial_not_stale_complete_result(self):
        self.seed()
        del self.data[self.two]
        result=self.prepare()
        self.assertEqual(result["status"],"validated")
        self.assertEqual(result["result"]["status"],"partial")
        self.assertFalse(result["menu_inventory_complete"])
        self.assertEqual([i["amount_display"] for i in result["result"]["items"]],["100"])
        self.assertTrue(any(self.two in w for w in result["warnings"]))

    def test_second_304_is_failure_not_repeated_retry(self):
        self.write([self.one])
        def not_modified(url,row,conditional):
            self.calls.append((url,dict(conditional)))
            return reply(304)
        result=self.prepare(not_modified)
        self.assertEqual(self.calls,[(self.one,{}),(self.one,{})])
        self.assertEqual(result["status"],"link_only")
        self.assertFalse(result["complete"])

    def test_fresh_non_reusable_200_invalidates_previous_conditional(self):
        self.seed()
        self.data[self.one]=image("blue")
        self.tags[self.one]='"a2"'
        def non_reusable(url,row,conditional):
            if url==self.one:
                self.calls.append((url,dict(conditional)))
                return reply(200,self.data[url],etag='"a2"',exact_url=False)
            return self.response(url,row,conditional)
        changed=self.prepare(non_reusable)
        self.assertEqual(self.calls[0],(self.one,{"etag":'"a1"'}))
        self.assertEqual(changed["status"],"review_required")
        finish(changed["run"],reading(changed,[("s1","200")]),cache=self.cache)
        self.calls.clear()
        self.prepare()
        self.assertEqual(self.calls[0],(self.one,{}))

    def no_store_response(self,url,row,conditional):
        self.calls.append((url,dict(conditional)))
        answer=Mock(headers=Message())
        answer.geturl.return_value=url
        answer.headers["Cache-Control"]="private, No-Store"
        answer.headers["ETag"]=self.tags[url]
        return plain._menu_asset_metadata(answer,Request(url),plain._MenuRedirects(),200,self.data[url])

    def derivative_snapshot(self):
        return {path.name:path.read_bytes() for path in self.cache.directory.rglob("*.json")
                if not path.name.startswith("image-")}

    def test_explicit_no_store_never_reuses_or_writes_derivatives_across_save_commands(self):
        self.write([self.one])
        task=self.prepare(self.no_store_response)
        self.assertEqual(task["status"],"review_required")
        self.assertEqual(task["cache_policy"],"source_no_store")
        self.assertEqual(task["known_pages"],[])
        self.assertEqual(list(self.cache.directory.rglob("*.json")),[])
        payload=reading(task,[("s1","100")])
        payload["items"][0].update(name_original="架空料理",source_locale="ja")
        # A new invocation has an enabled cache: the run must enforce its
        # explicit source policy independently of the caller/environment.
        separate=MenuMuseCache(self.cache.directory,enabled=True)
        pending=finish(task["run"],payload,cache=separate)
        self.assertEqual(pending["status"],"translation_required")
        self.assertEqual(pending["cache_policy"],"source_no_store")
        self.assertEqual(list(separate.directory.rglob("*.json")),[])
        final=finish_translations(task["run"],{key:"Fixture label" for key in pending["translation_pending"]},
                                  cache=MenuMuseCache(self.cache.directory,enabled=True))
        self.assertEqual(final["status"],"validated")
        self.assertEqual(final["cache_policy"],"source_no_store")
        self.assertEqual(final["result"]["items"][0]["name_translation"],"Fixture label")
        self.assertTrue(final["menu_inventory_complete"])
        self.assertTrue((Path(final["run"])/"result.json").is_file())
        self.assertEqual(list(separate.directory.rglob("*.json")),[])
        again=self.prepare(self.no_store_response)
        self.assertEqual(again["status"],"review_required")
        self.assertEqual(again["known_pages"],[])
        self.assertTrue(all(not conditional for _,conditional in self.calls))

    def test_no_store_policy_survives_visual_continuation(self):
        urls=[f"https://example.com/fixture-{n}.png" for n in range(8)]
        for n,url in enumerate(urls):
            self.data[url]=image((n*21,n*13,n*17))
            self.tags[url]=f'"fixture-{n}"'
        self.write(urls)
        first=self.prepare(self.no_store_response)
        self.assertEqual(first["status"],"review_required")
        self.assertTrue(first["continuation"])
        task=first
        while task["continuation"]:
            task=continuation(task["run"],task["continuation"],cache=MenuMuseCache(self.cache.directory,enabled=True))
            self.assertEqual(task["cache_policy"],"source_no_store")
        done=finish(first["run"],reading(first,[(f"s{n+1}",str(100+n)) for n in range(8)]),cache=self.cache)
        self.assertEqual(done["status"],"validated")
        self.assertEqual(done["cache_policy"],"source_no_store")
        self.assertEqual(len(done["result"]["items"]),8)
        self.assertEqual(len(self.calls),8)
        self.assertEqual(list(self.cache.directory.rglob("*.json")),[])

    def test_no_store_304_does_not_restore_prior_same_scope_derivatives(self):
        self.seed()
        before=self.derivative_snapshot()
        def response(url,row,conditional):
            if url==self.two and conditional:
                self.calls.append((url,dict(conditional)))
                answer=Mock(headers=Message())
                answer.geturl.return_value=url
                answer.headers["Cache-Control"]="no-store"
                answer.headers["ETag"]=self.tags[url]
                return plain._menu_asset_metadata(answer,Request(url),plain._MenuRedirects(),304)
            # Even if the unconditional response omits the flag, retain the
            # restrictive policy observed on this source during this run.
            return self.response(url,row,conditional)
        task=self.prepare(response)
        self.assertEqual(task["status"],"review_required")
        self.assertEqual(task["cache_policy"],"source_no_store")
        self.assertEqual(task["known_pages"],[])
        self.assertEqual(self.calls,[(self.one,{"etag":self.tags[self.one]}),(self.two,{"etag":self.tags[self.two]}),
                                     (self.two,{}),(self.one,{})])
        done=finish(task["run"],reading(task,[("s1","101"),("s2","151")]),cache=self.cache)
        self.assertEqual(done["status"],"validated")
        self.assertEqual(done["cache_policy"],"source_no_store")
        self.assertEqual([row["amount_display"] for row in done["result"]["items"]],["101","151"])
        self.assertEqual(self.derivative_snapshot(),before)
        self.assertEqual(list(self.cache.directory.rglob("image-*.json")),[])

    def test_no_store_independent_source_does_not_invalidate_current_safe_304_observation(self):
        self.write(menu_asset_sources={
            self.one:{"provider":"inline","branch_url":"https://inline.app/shop","channel":"dine-in"},
            self.two:{"provider":"official","branch_url":"https://example.com/other","channel":"delivery"}})
        self.seed()
        before=self.derivative_snapshot()
        def response(url,row,conditional):
            if url==self.two:
                return self.no_store_response(url,row,conditional)
            return self.response(url,row,conditional)
        task=self.prepare(response)
        self.assertEqual(task["status"],"review_required")
        self.assertEqual(task["cache_policy"],"source_no_store")
        self.assertEqual([page["asset_id"] for page in task["known_pages"]],["s1"])
        self.assertEqual(len(self.calls),2)
        done=finish(task["run"],reading(task,[("s2","155")]),cache=self.cache)
        self.assertEqual([row["amount_display"] for row in done["result"]["items"]],["100","155"])
        self.assertEqual(self.derivative_snapshot(),before)

    def test_no_store_failed_visual_fallback_keeps_private_run_but_not_translation_cache(self):
        self.write([self.one],menu_status="partial",menu_items=[{"name":"架空料理","source_locale":"ja"}])
        self.data[self.one]=b"unsupported no-store body"
        result=self.prepare(self.no_store_response)
        self.assertEqual(result["status"],"translation_required")
        self.assertEqual(result["cache_policy"],"source_no_store")
        done=finish_translations(result["run"],{key:"Fixture label" for key in result["translation_pending"]},
                                 cache=MenuMuseCache(self.cache.directory,enabled=True))
        self.assertEqual(done["status"],"native_partial")
        self.assertEqual(done["items"][0]["name_translation"],"Fixture label")
        self.assertEqual(list(self.cache.directory.rglob("*.json")),[])

    def test_invalid_fresh_body_invalidates_descriptor_and_yields_partial(self):
        self.seed()
        def partial(url,row,conditional):
            if url==self.one:
                raise InvalidMenuBody("Content-Range")
            return self.response(url,row,conditional)
        result=self.prepare(partial)
        self.assertEqual(result["result"]["status"],"partial")
        self.assertFalse(result["menu_inventory_complete"])
        self.calls.clear()
        self.prepare()
        self.assertEqual(self.calls[0],(self.one,{}))

    def test_pdf_descriptor_is_not_recorded(self):
        refresh=MenuImageRefresh(self.cache,"shop","inline","en","contract",{},self.response)
        refresh.pending["s1"]={"etag":'"pdf"'}
        asset=MenuAsset("s1","https://example.com/menu.pdf","a"*64,1,("b"*64,))
        group={"sources":[{"source_url":asset.source_url,"source_id":"s1"}]}
        refresh.observe(group,asset,[{"source_id":"s1","path":"/tmp/source.pdf"}])
        self.assertEqual(list(self.cache.directory.rglob("image-*.json")),[])


class TransportValidatorTest(TestCase):
    def test_etag_precedence_and_bounded_modified_time(self):
        date="Wed, 21 Oct 2015 07:28:00 GMT"
        self.assertEqual(validators('"x"',date),{"etag":'"x"'})
        self.assertEqual(validators('W/"x"',date),{"last_modified":date})
        self.assertEqual(validators('"bad\r\nTag"', "invalid"),{})

    def test_304_has_no_body_read_and_correct_header(self):
        url="https://example.com/a.png"
        headers=Message()
        headers["ETag"]='"x"'
        error=HTTPError(url,304,"Not Modified",headers,io.BytesIO())
        error.read=Mock(side_effect=AssertionError("304 has no body"))
        with patch.object(plain,"_allowed"), patch.object(web,"turn",return_value=nullcontext()), patch.object(web,"once",side_effect=error) as sent:
            result=plain.fetch_menu_asset_response(url,conditional={"etag":'"x"'})
        self.assertEqual(result,reply(304,etag='"x"'))
        self.assertEqual(sent.call_args.args[0].get_header("If-none-match"),'"x"')
        error.read.assert_not_called()

    def test_redirect_drops_validators_even_on_same_host(self):
        redirects=plain._MenuRedirects()
        request=Request("https://example.com/a",headers={"If-None-Match":'"x"',
                                    "If-Modified-Since":"Wed, 21 Oct 2015 07:28:00 GMT"})
        with patch.object(plain,"_allowed"):
            next_request=redirects.redirect_request(request,None,302,"Found",{},"https://example.com/b")
            self.assertTrue(redirects.redirected)
            self.assertIsNone(next_request.get_header("If-none-match"))
            self.assertIsNone(next_request.get_header("If-modified-since"))
            with self.assertRaises(ValueError):
                redirects.redirect_request(request,None,302,"Found",{},"https://different.example.com/b")

    def test_last_modified_and_200_body_bound(self):
        url="https://example.com/a.png"
        data=image("white")
        date="Wed, 21 Oct 2015 07:28:00 GMT"
        answer=Mock()
        answer.getcode.return_value=200
        answer.geturl.return_value=url
        answer.headers=Message()
        answer.headers["Last-Modified"]=date
        answer.headers["Content-Length"]=str(len(data))
        answer.read.return_value=data
        with patch.object(plain,"_allowed"), patch.object(web,"turn",return_value=nullcontext()), patch.object(web,"once",return_value=nullcontext(answer)) as sent:
            result=plain.fetch_menu_asset_response(url,conditional={"last_modified":date},max_bytes=len(data))
        self.assertEqual(result,reply(200,data,last_modified=date))
        self.assertEqual(sent.call_args.args[0].get_header("If-modified-since"),date)
        answer.read.assert_called_once_with(len(data)+1)

    def test_no_store_or_ambiguous_representation_cannot_seed_descriptor(self):
        url="https://example.com/a.png"
        answer=Mock()
        answer.geturl.return_value=url
        answer.headers=Message()
        answer.headers["ETag"]='"a"'
        answer.headers["Cache-Control"]="max-age=10"
        answer.headers["Cache-Control"]="no-store"
        result=plain._menu_asset_metadata(answer,Request(url),plain._MenuRedirects(),200,b"data")
        self.assertFalse(result["exact_url"])
        self.assertTrue(result["no_store"])
        del answer.headers["Cache-Control"]
        answer.headers["Vary"]="Accept"
        answer.headers["Vary"]="*"
        result=plain._menu_asset_metadata(answer,Request(url),plain._MenuRedirects(),200,b"data")
        self.assertFalse(result["exact_url"])
        self.assertFalse(result["no_store"])

    def test_partial_200_content_range_rejected_even_with_valid_image(self):
        url="https://example.com/a.png"
        answer=Mock()
        answer.geturl.return_value=url
        answer.getcode.return_value=200
        answer.headers=Message()
        answer.headers["Content-Range"]="bytes 0-99/200"
        answer.read.return_value=image("white")
        with patch.object(plain,"_allowed"), patch.object(web,"turn",return_value=nullcontext()), patch.object(web,"once",return_value=nullcontext(answer)):
            with self.assertRaises(InvalidMenuBody):
                plain.fetch_menu_asset_response(url)
        answer.read.assert_not_called()

    def test_explicit_http_refusals_hold_only_same_host(self):
        web.resume()
        self.addCleanup(web.resume)
        for status in (401,403,429):
            with self.subTest(status=status):
                web.resume()
                url="https://example.com/a.png"
                another="https://example.com/b.png"
                other="https://other.example.com/a.png"
                error=HTTPError(url,status,"refused",{"Retry-After":"240"},None)
                answer=Mock()
                answer.geturl.return_value=other
                answer.getcode.return_value=200
                answer.headers=Message()
                answer.read.return_value=image("white")
                @contextmanager
                def paced(url, *, rank=0, stopped):
                    stopped()
                    yield
                with patch.object(plain,"_allowed"), patch.object(host_turn,"turn",side_effect=paced), patch.object(host_turn,"slow_down"), patch.object(web,"once",side_effect=[error,nullcontext(answer)]) as sent:
                    with self.assertRaises(HTTPError) as refused:
                        plain.fetch_menu_asset_response(url)
                    self.assertEqual(refused.exception.code,status)
                    with self.assertRaises(HTTPError) as stopped:
                        plain.fetch_menu_asset_response(another)
                    self.assertEqual(stopped.exception.code,status)
                    if status==429:
                        self.assertGreaterEqual(int(stopped.exception.headers["Retry-After"]),239)
                    result=plain.fetch_menu_asset_response(other)
                self.assertEqual(result["status"],200)
                self.assertEqual([call.args[0].full_url for call in sent.call_args_list],[url,other])

    def test_each_same_host_redirect_has_separate_turn_without_validator(self):
        start="https://example.com/a.png"
        target="https://example.com/b.png"
        headers=Message()
        headers["Location"]="/b.png"
        error=HTTPError(start,302,"Found",headers,io.BytesIO())
        answer=Mock()
        answer.geturl.return_value=target
        answer.getcode.return_value=200
        answer.headers=Message()
        answer.headers["ETag"]='"b"'
        answer.read.return_value=image("black")
        with patch.object(plain,"_allowed"), patch.object(web,"turn",side_effect=lambda *_:nullcontext()) as turn, patch.object(web,"once",side_effect=[error,nullcontext(answer)]) as sent:
            result=plain.fetch_menu_asset_response(start,conditional={"etag":'"a"'})
        self.assertFalse(result["exact_url"])
        self.assertEqual([call.args[0] for call in turn.call_args_list],[start,target])
        self.assertTrue(all(call.kwargs["follow"] is False for call in sent.call_args_list))
        self.assertEqual(sent.call_args_list[0].args[0].get_header("If-none-match"),'"a"')
        self.assertIsNone(sent.call_args_list[1].args[0].get_header("If-none-match"))
