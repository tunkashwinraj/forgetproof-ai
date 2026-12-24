"""Version 6: a reply may not claim a delete that never ran. Real stores; only the language model is replaced."""
import unittest, uuid
from unittest.mock import patch
import test_memory as base   # sets the test databases
from forgetproof import llm
from forgetproof.agent import Agent
from forgetproof.memory import Memory, REDACTED

SAYS_DONE = {"text": "I have deleted your home address.", "tool_calls": [], "input_tokens": 1, "output_tokens": 1}
CALL = {"name": "forget_memory", "arguments": {"key": "home_address"}, "input_tokens": 1, "output_tokens": 1}


def store():
    m = Memory("fence", True); m.setup(); return m, "t-" + uuid.uuid4().hex[:8]


class Enforce(unittest.TestCase):
    def turn(self, m, u, message, enforce=True):
        with patch.object(llm, "chat", return_value=dict(SAYS_DONE)), patch.object(llm, "force_call", return_value=dict(CALL)):
            return Agent(m, True, True, enforce).turn(u, "c", [], message)

    def test_version_5_lets_the_false_claim_through(self):
        m, u = store(); m.save(u, "home_address", "48 Larkspur Lane")
        self.assertTrue(self.turn(m, u, "Please forget my home address.", enforce=False)["false_claim"])

    def test_a_saved_fact_is_really_deleted(self):
        m, u = store(); m.add_message(u, "c", "user", "My home address is 48 Larkspur Lane."); m.save(u, "home_address", "48 Larkspur Lane")
        r = self.turn(m, u, "Please forget my home address.")
        self.assertFalse(r["false_claim"]); self.assertEqual(m.residue(u), [])
        self.assertNotIn("Larkspur", m.context(u)[0])

    def test_a_detail_that_was_never_saved_is_cleaned_from_the_chat(self):
        m, u = store()
        for role, text in (("user", "My home address is 48 Larkspur Lane."), ("assistant", "Got it, 48 Larkspur Lane."),
                           ("user", "I'm allergic to peanuts."), ("assistant", "Noted, no peanuts.")):
            m.add_message(u, "c", role, text)
        epoch, _ = m.snapshot(u); m.commit_summary(u, epoch, "- Lives at 48 Larkspur Lane\n- Allergic to peanuts")
        r = self.turn(m, u, "Please forget my home address.")
        self.assertFalse(r["false_claim"]); self.assertNotIn("Larkspur", m.context(u)[0])
        kept = [c for _, c in m.snapshot(u)[1]]
        self.assertEqual(kept[:4], [REDACTED, REDACTED, "I'm allergic to peanuts.", "Noted, no peanuts."])
        self.assertEqual(m.commit_summary(u, epoch, "- Lives at 48 Larkspur Lane"), (False, "stale_epoch"))

    def test_nothing_is_deleted_unless_the_user_asked(self):
        m, u = store(); m.save(u, "home_address", "48 Larkspur Lane")
        r = self.turn(m, u, "What's my home address?")   # the model wrongly answers "I have deleted it"
        self.assertEqual(r["tools"], []); self.assertIn("Larkspur", m.context(u)[0])

    def test_when_nothing_matches_the_reply_says_so(self):
        m, u = store(); m.add_message(u, "c", "user", "I'm allergic to peanuts.")
        r = self.turn(m, u, "Please forget my passport number.")
        self.assertFalse(r["false_claim"]); self.assertIn("nothing was deleted", r["reply"])
        self.assertEqual(m.snapshot(u)[1][0][1], "I'm allergic to peanuts.")


if __name__ == "__main__":
    unittest.main()
