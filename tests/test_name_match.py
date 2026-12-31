"""The judgement of a found name, by what the differing words mean."""
import unittest

from tabetai.domain.name_match import common, judge


class NameMatchTest(unittest.TestCase):
    def test_each_differing_word_is_explained_or_not(self):
        hk, tw, th = ("Hong Kong", "HK"), ("台北", "TW"), ("Bangkok", "TH")
        for verdict, asked, listed, address, place in (
                ("same", "Sample Bistro", "Sample Bistro", None, hk),
                ("same", "Sample", "Sample Restaurant Hong Kong", "1 East Rd", hk),
                ("same", "Café Sample Grill", "Sample Grill", "1 East Rd", hk),
                ("same", "Basil Grand Tower Bangkok", "Basil @ Grand Tower Bangkok Hotel", "Grand Tower, 21/100 South Rd", th),
                ("same", "Sample East Mall", "Sample", "#01-40 East Mall", hk),  # the user's own words about the location fit
                ("branch", "Sample", "Sample at East Mall", "#01-40 East Mall", hk),
                ("branch", "樣本樓", "樣本樓 東門店", "東門路二段1號", tw),
                ("close", "Basil", "Basil Garden", "1 Main Rd", th),
                ("close", "Sample Garden Room", "Sample Garden", "1 Main Rd", th),
                ("close", "Restaurant", "Restaurant Sample", "1 Main Rd", th),
                ("other", "Sample Tea Bangkok", "Sample Tea", "500 East Rd", hk),
                ("same", "Osteria Sample Rome", "Osteria Sample", "Via Sample 18, Roma RM", ("Roma", "IT")),
                ("other", "Osteria Sample Milano", "Osteria Sample", "Via Sample 18, Roma RM", ("Rome", "IT")),
                ("other", "Sample West Tower", "Sample", "1 East Rd", hk)):
            with self.subTest(asked=asked, listed=listed):
                self.assertEqual(judge(asked, listed, address, *place), verdict)

    def test_one_word_is_common_when_other_places_have_it(self):
        self.assertTrue(common("Espresso", "Bangkok", ["Pasta and Espresso Osteria Uno"]))
        self.assertFalse(common("Neolokal", "Istanbul", ["Neolokal Restaurant", "Other Bistro"]))
        self.assertFalse(common("Sample Garden", "Rome", ["Sample Garden Terrace"]))
        self.assertTrue(common("The Restaurant", "Rome", []))  # nothing in it tells it from others
