"""Agreed behavior, each rule pinned in the one file that owns it.

Wayne (2026-12-22): organize the complete flow, confirm it, then execute
by the flow instead of by feel. These tests pin that contract so a later
edit cannot silently reintroduce preview cards, silent waiting, partial
presentation, Secure Vault login, or waitlist re-confirmation.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MUSE = ROOT / "integrations/muse"


def read(path):
    return path.read_text(encoding="utf-8")


class FlowContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.flow = read(MUSE / "FLOW.md")
        cls.muse_skill = read(MUSE / "SKILL.md")
        cls.booking = " ".join(read(MUSE / "references" / "booking.md").split())

    def test_the_entry_hands_a_pick_to_the_flow(self):
        self.assertIn("`FLOW.md` takes over from a pick", " ".join(self.muse_skill.split()))
        self.assertIn("Submit, change or cancel a booking only through `FLOW.md`", self.muse_skill)

    def test_flow_states_and_gates_present(self):
        for state in self.flow.split("\n## State ")[1:]:
            if not state.startswith("12:"):  # one question after the visit has nothing to hold back
                self.assertIn("\nGate: ", state)
        self.assertEqual(re.findall(r"^## State (\d+):", self.flow, re.M), [str(n) for n in range(6, 14)])

    def test_core_rules_pinned(self):
        owners = {
            "SKILL.md": ("Before call 1 send one short line", "Never show preview or partial cards", "one message",
                         "Never leave the user waiting in silence", "Do not send mascot images"),
            "FLOW.md": ("exactly one final confirmation", "seat-only by default", "never pop a Secure Vault",
                        "book immediately without re-confirming", "cannot guarantee", "recommend --available-only",
                        "actually visited only", "secure the new booking first", "Never submit twice"),
            "DESIGN.md": ("background-image", "Hiding a broken image is not a fix"),
            "references/booking.md": ("None earned or used",),
            "references/errors.md": ("3 attempts", "Do not run it again"),
            "references/recommendation.md": ("Check before sending",),
        }
        for name, phrases in owners.items():
            text = " ".join(read(MUSE / name).lower().split())
            for phrase in phrases:
                self.assertIn(phrase.lower(), text, f"{name}: {phrase}")

    def test_nearby_location_contract(self):
        # Nearby requests use paired-device location. One file owns the steps.
        place = " ".join(read(MUSE / "references" / "place.md").lower().split())
        for phrase in ("location.get", "when_chatting", "background tracking", "outside japan", "no lat/lng option",
                       "never saved", "ask for the area", "one fix per nearby"):
            self.assertIn(phrase, place, phrase)
        self.assertIn("`references/place.md`", self.muse_skill)
        self.assertNotIn("location.get", self.flow + self.muse_skill)

    def test_a_place_with_two_meanings_is_asked_before_the_search(self):
        skill = " ".join(self.muse_skill.split())
        rule = skill[skill.index("**Is the place certain?**"):skill.index("**Asking anything else?**")]
        for phrase in ("Ask first", "京橋", "仙台牛舌", "it is a chain", "the name is not the area",
                       "Skip it if the chat already says", "all-you-can-eat in the same message"):
            self.assertIn(phrase, rule)
        self.assertLess(skill.index("**Is the place certain?**"), skill.index("**Call 1**"))

    def test_changing_a_condition_or_stopping_is_defined(self):
        again = " ".join(read(MUSE / "references" / "recommendation.md").split())
        self.assertIn("If the user only changes a condition", again)
        self.assertIn("without `--skip-shown`, because the same places may still fit", again)
        flow = " ".join(read(MUSE / "FLOW.md").split())
        self.assertIn("If they stop, say that nothing was booked", flow)
        self.assertIn("check the same slot on the `also_on` pages", flow)
        self.assertIn("A new request replaces the one still running", " ".join(self.muse_skill.split()))

    def test_other_platforms_are_searched_and_muse_books_there_too(self):
        self.assertIn("--also all", self.muse_skill)
        rules = " ".join(read(MUSE / "references" / "platforms.md").split())
        self.assertIn("fill in the form and submit it yourself", rules)
        for step in ("login", "card", "3D Secure", "passkey", "bot check"):
            self.assertIn(step, rules[rules.index("The user does only"):])
        flow = " ".join(self.flow.split())
        self.assertIn("On every platform and on the restaurant's own site, you fill in the form and submit it", flow)
        self.assertNotIn("instead of States 7 and 8", flow)
        for text in (rules, self.booking):
            self.assertNotRegex(text, r"[Tt]he user [^.]*\bsubmits\b|You do not fill in")
        self.assertIn("It is not a low rating", rules)

    def test_the_user_chooses_the_platform_when_there_is_a_choice(self):
        flow = " ".join(self.flow.split())
        for phrase in ("on every platform in one call", "let the user choose", "Only one can", "Not open yet is not full"):
            self.assertIn(phrase, flow)
        rules = " ".join(read(MUSE / "references" / "platforms.md").split())
        for phrase in ("`choices`", "--card", "never a guess", "`not_open_yet`"):
            self.assertIn(phrase, rules)

    def test_opentable_goes_through_the_connector_after_the_pick(self):
        flow = " ".join(self.flow.split())
        self.assertIn("`references/opentable.md`", flow)
        rules = " ".join(read(MUSE / "references" / "opentable.md").split())
        for phrase in ("built-in OpenTable connector", "opentable-match", "opentable-offer", "Only `proven`",
                       "never repeat the call", "Not during a search", "terms line"):
            self.assertIn(phrase, rules)

    def test_a_new_search_takes_taps_and_typed_answers(self):
        text = " ".join(read(MUSE / "references" / "recommendation.md").split())
        rule = text[text.index("## Search again"):text.index("## Manual handoff")]
        for phrase in ("`muse.create_options`", "A typed answer is equally accepted", "may name several changes",
                       "太貴了", "想換地區", "想吃別的", "評分高一點", "換個氣氛", "條件一樣，換別間",
                       "--skip-shown"):
            self.assertIn(phrase, rule)

    def test_no_contradictory_instructions(self):
        design = read(MUSE / "DESIGN.md")
        install = read(ROOT / "INSTALL.md")
        # Broken-image hiding and <img> hero were the failed fixes.
        self.assertNotIn("Broken images hide themselves", design)
        self.assertNotIn("used directly as `src`", design)
        self.assertIn("background-image", design)
        # Tabi images are not sent in chat.
        self.assertNotIn("sends in chat at", install)
        # Manual search+card assembly must not return as step 1.
        self.assertNotIn("pick the best 5, fetch courses/photos/reviews/menu with `card`",
                         self.muse_skill)

    def test_flow_ships_with_install_and_bundle(self):
        install = read(ROOT / "INSTALL.md")
        self.assertIn("integrations/muse/FLOW.md", install)
        builder = read(ROOT / "tools/build_skill_bundle.py")
        for filename in ("FLOW.md", "food.db", "food-manifest.json"):
            self.assertIn(filename, builder)
        self.assertIn("`references/food-guide.md`", self.muse_skill)

    def test_card_presentation_contract(self):
        # Cards were once attached as HTML files because no text said how to
        # show them. SKILL is always read, so it owns the mechanism for every card.
        for marker in ("widget.create_html_file_widget", "[[hatch_widget:", "fallback_text", "sandbox://",
                       "Map tokens by path", "in `cards` order",
                       "muse.create_options", "tool_search.load_tool_namespace", "success cards"):
            self.assertIn(marker, self.muse_skill, marker)
            self.assertNotIn("widget.create_html_file_widget", self.flow)

    def test_picker_contract(self):
        # Missing date/time/party uses the picker; typed answers stay fine.
        # A widget button cannot reach the agent, so a chat option triggers.
        flow = " ".join(self.flow.split())
        for marker in ("never a plain-text question", "equally accepted",
                       "cannot start or observe the agent",
                       "chat option is the trigger",
                       "No background watcher or polling",
                       "message is the loading signal"):
            self.assertIn(marker, flow, marker)
        self.assertIn("tabelog.py picker", self.booking)
        self.assertIn("widget.state", self.booking)
        design = read(MUSE / "DESIGN.md")
        for marker in ("max-width 388px", "circular day cells", "glass popover",
                       "stepper", "liquid-glass tokens", "blur(40px)",
                       "no in-picker cta"):
            self.assertIn(marker, design.lower(), marker)

    def test_first_run_guide_contract(self):
        skill = " ".join(read(MUSE / "references/first-run.md").split())
        self.assertIn("read `references/first-run.md`", self.muse_skill)
        for marker in ("# First run", "onboarding check", "onboarding seen",
                       "我不吃辣和生食、喜歡安靜禁菸的店，先記住，之後推薦自動避開",
                       "冬天在金澤，什麼季節料理最好吃？順便幫我找店",
                       "明天晚上新宿兩個人，只推現在訂得到的，滿了就幫我候補盯位",
                       "第一次用會跳允許卡？先看常見問題 Q&A",
                       "always allow this website",
                       "這家銀座燒肉先幫我收藏起來，下次去銀座提醒我附近有這家",
                       "favorite add", "is an example in Japan, not the user's situation",
                       "Never save the", "skip the guide",
                       "greeting_widget", "widget.create_html_file_widget",
                       "whole greeting", "one widget",
                       "Never split it",
                       "no markdown image",
                       "one small line after them",
                       "Japan, Korea, Taiwan, US"):
            self.assertIn(marker, skill, marker)
        self.assertNotIn("![Tabi](sandbox://", skill)
        self.assertIn("`references/first-run.md`", self.flow)

    def test_booking_details_contract(self):
        for marker in ("Katakana reading is never required", "Generate it from the name's pronunciation",
                       "Optional fields are not asked", "booking_privacy_note"):
            self.assertIn(marker, self.booking, marker)
        self.assertIn("with the privacy note", self.flow)


if __name__ == "__main__":
    unittest.main()
