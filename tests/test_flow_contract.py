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
DUET = ROOT / "integrations/claude-duet"


def read(path):
    return path.read_text(encoding="utf-8")


class FlowContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.flow = read(MUSE / "FLOW.md")
        cls.muse_skill = read(MUSE / "SKILL.md")
        cls.duet_skill = read(DUET / "SKILL.md")

    def test_flow_copies_identical(self):
        self.assertEqual(self.flow, read(DUET / "FLOW.md"))

    def test_both_skills_point_at_flow_first(self):
        for skill in (self.muse_skill, self.duet_skill):
            self.assertIn("Canonical flow (read first", skill)
            self.assertIn("FLOW.md", skill)
            self.assertLess(skill.index("Canonical flow"),
                            skill.index("Never leave the user waiting"))

    def test_flow_states_and_gates_present(self):
        for state in range(13):
            self.assertIn(f"## State {state} ", self.flow)
        for gate in ("Gate:", "Forbidden at every state", "Change control",
                     "Host gate"):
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
        # Wayne (2026-12-22): cards were attached as HTML files because
        # "publish the HTML" never said how. Pin the widget mechanism.
        muse_docs = {
            "SKILL.md": self.muse_skill,
            "FLOW.md": self.flow,
            "DESIGN.md": read(MUSE / "DESIGN.md"),
            "references/recommendation.md": read(
                MUSE / "references" / "recommendation.md"),
            "references/booking.md": read(
                MUSE / "references" / "booking.md"),
        }
        for name, doc in muse_docs.items():
            self.assertIn("widget.create_html_file_widget", doc, name)
            self.assertIn("[[hatch_widget:", doc, name)
            self.assertIn("fallback_text", doc, name)
            self.assertIn("sandbox://", doc, name)  # named as forbidden
            self.assertNotIn("Publish the HTML unchanged", doc, name)
        for name in ("SKILL.md", "FLOW.md", "DESIGN.md",
                     "references/recommendation.md"):
            self.assertIn("muse.create_options", muse_docs[name], name)
            self.assertIn("tool_search.load_tool_namespace",
                          muse_docs[name], name)
        # FLOW copies stay identical and host-aware; Duet must not copy
        # Muse widget syntax, but keeps the no-file rule.
        self.assertEqual(self.flow, read(DUET / "FLOW.md"))
        self.assertIn("never Muse widget syntax", self.flow)
        self.assertIn("never copy Muse widget syntax", self.duet_skill)
        self.assertIn("never attach", self.duet_skill.lower())

    def test_picker_contract(self):
        # Wayne (2026-12-22): collect missing date/time/party with the
        # picker widget, not plain text; typed answers stay acceptable.
        booking = read(MUSE / "references" / "booking.md")
        design = read(MUSE / "DESIGN.md")
        for name, doc in (("SKILL.md", self.muse_skill),
                          ("FLOW.md", self.flow),
                          ("references/booking.md", booking)):
            self.assertIn("tabelog.py picker", doc, name)
            self.assertIn("widget.state", doc, name)
        self.assertIn("never a\n   plain-text question", self.flow)
        self.assertIn("equally", self.flow)
        self.assertIn("max-width 388px", design)
        self.assertIn("circular day cells", design)
        self.assertIn("glass popover", design)
        self.assertIn("stepper", design)
        self.assertIn("Muse-only widget UI", self.duet_skill)
        self.assertIn("liquid-glass tokens", design)
        self.assertIn("blur(40px)", design)
        self.assertIn("summary line", design)

    def test_picker_options_trigger_contract(self):
        # Wayne (2026-12-22): no in-picker CTA — bridge is
        # getState/setState only, widget fetch() is blocked, no
        # agent->widget push (all verified live). The chat options
        # button under the picker is the trigger; no watcher.
        booking = read(MUSE / "references" / "booking.md")
        design = read(MUSE / "DESIGN.md")
        for name, doc in (("SKILL.md", self.muse_skill),
                          ("FLOW.md", self.flow),
                          ("references/booking.md", booking)):
            self.assertIn("tabelog.py picker", doc, name)
            self.assertIn("widget.state", doc, name)
        for marker in ("no\n   in-picker CTA, confirm view, or spinner",
                       "only `getState`/`setState`",
                       "external HTTPS is blocked",
                       "chat options button is the\n   reliable trigger",
                       "No background watcher/polling",
                       "that message is the loading signal",
                       "never silent"):
            self.assertIn(marker, self.flow, marker)
        self.assertIn("chat button is the trigger", booking)
        self.assertIn("no in-picker cta", design.lower())
        self.assertIn("picker has no CTA", self.muse_skill)
        self.assertIn("ack at once", self.muse_skill)

    def test_booking_details_contract(self):
        # Wayne (2026-12-22): katakana auto-generated, never required
        # from the user; optional fields default when not given; ask
        # required only, with the one-line privacy note.
        booking = read(MUSE / "references" / "booking.md")
        for marker in ("Katakana\n   reading is never required",
                       "auto-generate a plausible katakana",
                       "Optional fields — occasion,",
                       "never asked: not given means",
                       "booking_privacy_note",
                       "does not collect/store personal information"):
            self.assertIn(marker, self.flow, marker)
        self.assertIn("Katakana reading is never required", booking)
        self.assertIn("Optional fields are not asked", booking)
        self.assertIn("booking_privacy_note", booking)
        self.assertIn("Katakana\n  auto-generated, never required",
                      self.muse_skill)
        # Waitlist path follows the same rules.
        self.assertIn("katakana auto-generated, optional fields default",
                      self.flow)

    def test_duet_read_only_gate(self):
        self.assertIn("stops before FLOW State 7", self.duet_skill)
        self.assertIn("stops before State 7", self.flow)


if __name__ == "__main__":
    unittest.main()
