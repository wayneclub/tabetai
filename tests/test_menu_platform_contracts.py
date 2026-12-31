"""All registered menu providers and shared selected-menu source contracts."""
import sys
from pathlib import Path
from contextlib import nullcontext
from unittest import TestCase
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from tabetai.cli import _selected_menu_detail
from tabetai.providers.profiles import PROFILES
from tabetai.providers.adapters.list_workflow import known_menu
from tabetai.domain.values import full_menu_items,card_menu_items
from tabetai.application.integration.combined import completed
from tabetai.providers.official_menu import read_site


class MenuPlatformContracts(TestCase):
    def test_registered_capability_inventory_is_explicit(self):
        self.assertEqual({p.name for p in PROFILES},{"tabelog","tablecheck","ikyu","hotpepper","omakase","opentable","yelp","google_maps","resy","inline","tripadvisor","ifoodie","naver","kakao","catchtable","wongnai","openrice","eatigo","hungry_hub","chope","grab_dineout","sevenrooms","thefork","reztoran","eatapp","zomato"})

    def test_warm_menu_retains_scope_hints_and_assets(self):
        page={"menu":[{"name":"popular","source":"dish_hint"}],"menu_status":"partial","menu_hints_only":True,"menu_scope":"dish_hints","menu_source":"popular_dishes","menu_files":["https://example.com/menu.pdf"],"menu_links":[{"url":"https://example.com/menu.pdf"}]}
        cached=known_menu(page)
        for key in ("menu_status","menu_scope","menu_source","menu_hints_only","menu_files","menu_links"):
            self.assertEqual(cached[key],page[key])
        self.assertEqual(full_menu_items(cached),[])
        self.assertEqual(card_menu_items(cached),[])

    def test_source_category_description_and_non_dish_labels(self):
        result=full_menu_items({"provider":"reztoran","menu":[{"name":"Tea","category":"Drinks","menu_description":"spicy","price_text":"€4"},{"name":"Food menu","source":"menu_link"},{"name":"Upgrade","source":"booking_upgrade"}]})
        self.assertEqual(len(result),1);self.assertEqual(result[0]["section"],"Drinks");self.assertEqual(result[0]["description"],"spicy")
        self.assertTrue(result[0]["source_annotations"])

    def test_selected_hook_once_and_optional_failure_keeps_source_rows(self):
        calls=[]
        class Catalog:
            def detail(self,url,locale):
                calls.append("detail");return {"id":"one","provider":"thefork","menu":[{"name":"Tea"}]}
            def selected_menu(self,venue,locale,info):
                calls.append("selected");return {"menu_photos":["https://example.com/menu.png"],"menu_status":"partial"}
        class Provider:
            def limits(self):return nullcontext()
            def catalog(self):return Catalog()
        row={"provider":"thefork","url":"https://thefork.com/one","place":{"id":"one"}}
        result=_selected_menu_detail(row,Provider(),"en")
        self.assertEqual(calls,["detail","selected"]);self.assertEqual(result["menu"][0]["name"],"Tea")
        self.assertEqual(result["menu_photos"],["https://example.com/menu.png"])
        def fail(*args):raise OSError("menu unavailable")
        Catalog.selected_menu=fail
        result=_selected_menu_detail(row,Provider(),"en")
        self.assertEqual(result["menu_status"],"partial");self.assertEqual(result["menu"][0]["name"],"Tea")
        self.assertEqual(_selected_menu_detail({**row,"place":{"id":"another"}},Provider(),"en"),{})

    def test_proven_partner_links_stay_attributed_and_not_dishes(self):
        info={"provider":"google_maps","menu":[]}
        pages=[{"proven":True,"provider":"eatapp","url":"https://eatapp.co/example","menu_files":["https://ucarecdn.com/menu.pdf"],"menu_status":"link_only"},{"proven":False,"provider":"yelp","url":"https://yelp.com/other","menu_files":["https://example.com/other.pdf"]}]
        result=completed(info,pages)
        self.assertEqual(result["menu_files"],["https://ucarecdn.com/menu.pdf"])
        self.assertEqual(result["menu_asset_sources"]["https://ucarecdn.com/menu.pdf"]["provider"],"eatapp")
        self.assertEqual(full_menu_items(result),[])

    def test_non_maps_official_branch_read_only_after_exact_selected_address(self):
        row={"provider":"eatapp","id":"one","name":"Example Bistro","address":"123 Main Street, Town","official_url":"https://example.com/"}
        def fetch(url,**kw):return '<h1>Wrong Bistro</h1><p>123 Main Street</p><a href="/menu.pdf">Menu</a>'
        self.assertEqual(read_site(row,fetch,selected=True),{})
        self.assertEqual(read_site(row,fetch),{})
