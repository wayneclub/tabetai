"""Flow-contract tests: FLOW.md is canonical, shipped, and not contradicted.

Wayne (2026-12-22): organize the complete flow, confirm it, then execute
by the flow instead of by feel. These tests pin that contract so a later
edit cannot silently reintroduce preview cards, silent waiting, partial
presentation, Secure Vault login, or waitlist re-confirmation.
"""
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

    def test_skill_points_at_flow_first(self):
        self.assertIn("Canonical flow (read first", self.muse_skill)
        self.assertIn("FLOW.md", self.muse_skill)
        self.assertLess(self.muse_skill.index("Canonical flow"),
                        self.muse_skill.index("Never leave the user waiting"))

    def test_flow_states_and_gates_present(self):
        for state in range(13):
            self.assertIn(f"## State {state} ", self.flow)
        for gate in ("Gate:", "Forbidden at every state", "Change control"):
            self.assertIn(gate, self.flow)

    def test_core_rules_pinned(self):
        required = (
            "waiting line first, before any tool starts",
            "No preview stage",
            "all 5 full cards together in one message",
            "Pre-presentation verification",
            "background-image",
            "Hiding a broken image is not a fix",
            "exactly one final confirmation",
            "seat-only by default",
            "never pop a Secure Vault",
            "no V points earned or",
            "book immediately without re-confirming",
            "cannot guarantee",
            "recommend --available-only",
            "3 attempts",
            "actually visited only",
            "secure the new",
            "Do not send Tabi images",
        )
        normalized = " ".join(self.flow.lower().split())
        for phrase in required:
            self.assertIn(" ".join(phrase.lower().split()), normalized, phrase)

    def test_nearby_location_contract(self):
        # Wayne (2026-12-22): nearby requests use paired-device location.
        rec = read(MUSE / "references" / "recommendation.md")
        self.assertIn("`FLOW.md` State 1, nearby mode", rec)
        for text in (self.flow, self.muse_skill):
            normalized = " ".join(text.lower().split())
            for phrase in ("location.get", "when_chatting",
                           "background tracking", "outside japan",
                           "never saved", "ask for the area"):
                self.assertIn(phrase, normalized, phrase)
        self.assertIn("Nearby mode (device location", self.flow)
        self.assertIn("no coordinate dataset", self.flow.lower())
        self.assertIn("one fix per nearby", self.flow.lower())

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
        for filename in ("FLOW.md", "FOOD-KNOWLEDGE.md",
                         "FOOD-TOPOLOGY.md", "FOOD-TOPOLOGY.json"):
            self.assertIn(filename, builder)

    def test_card_presentation_contract(self):
        # Cards were once attached as HTML files because no text said how to
        # show them. FLOW owns the mechanism; SKILL carries it for the
        # recommendation path, which never opens FLOW.
        for name, doc in (("FLOW.md", self.flow), ("SKILL.md", self.muse_skill)):
            for marker in ("widget.create_html_file_widget", "[[hatch_widget:",
                           "fallback_text", "sandbox://", "muse.create_options",
                           "tool_search.load_tool_namespace"):
                self.assertIn(marker, doc, f"{name}: {marker}")
        for name in ("DESIGN.md", "references/recommendation.md",
                     "references/booking.md"):
            self.assertIn("`FLOW.md` State 5", read(MUSE / name), name)

    def test_picker_contract(self):
        # Missing date/time/party uses the picker; typed answers stay fine.
        # A widget button cannot reach the agent, so a chat option triggers.
        flow = " ".join(self.flow.split())
        for marker in ("tabelog.py picker", "widget.state",
                       "never a plain-text question", "equally accepted",
                       "cannot start or observe the agent",
                       "chat option is the trigger",
                       "No background watcher/polling",
                       "message is the loading signal"):
            self.assertIn(marker, flow, marker)
        booking = read(MUSE / "references" / "booking.md")
        self.assertIn("tabelog.py picker", booking)
        self.assertIn("chat button is the trigger", booking)
        design = read(MUSE / "DESIGN.md")
        for marker in ("max-width 388px", "circular day cells", "glass popover",
                       "stepper", "liquid-glass tokens", "blur(40px)",
                       "no in-picker cta"):
            self.assertIn(marker, design.lower(), marker)

    def test_booking_details_contract(self):
        flow = " ".join(self.flow.split())
        for marker in ("Katakana reading is never required",
                       "auto-generate a plausible katakana",
                       "are never asked: not given means",
                       "booking_privacy_note",
                       "does not collect/store personal information",
                       "katakana auto-generated, optional fields default"):
            self.assertIn(marker, flow, marker)
        booking = read(MUSE / "references" / "booking.md")
        for marker in ("Katakana reading is never required",
                       "Optional fields are not asked", "booking_privacy_note"):
            self.assertIn(marker, booking, marker)


if __name__ == "__main__":
    unittest.main()
