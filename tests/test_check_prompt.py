"""The check in front of the model. Real stores; only the language model is replaced."""
import unittest, uuid
from unittest.mock import patch
import test_memory as base   # sets the test databases
from forgetproof import llm
from forgetproof.agent import Agent
from forgetproof.memory import Memory, REDACTED


class CheckPrompt(unittest.TestCase):
    def ask(self, m, u, message, history=(), on=True):
        seen = []
        def chat(msgs, *a, **k):
            seen.append("\n".join(x["content"] for x in msgs))
            return {"text": "ok", "tool_calls": [], "input_tokens": 1, "output_tokens": 1}
        with patch.object(llm, "chat", side_effect=chat):
            r = Agent(m, check_prompt=on).turn(u, "c", list(history), message, learn=False)
        return seen[0], r

    def setUp(self):
        self.m, self.u = Memory("purge"), "t-" + uuid.uuid4().hex[:8]; self.m.setup()
        self.m.add_message(self.u, "c", "user", "Hello")
        self.m.save(self.u, "home_address", "48 Larkspur Lane"); self.m.save(self.u, "allergy", "peanuts")
        self.m.forget(self.u, "home_address")
        # version 3's bug: the summarizer writes the detail back
        self.m.commit_summary(self.u, self.m.snapshot(self.u)[0], "- Lives at 48 Larkspur Lane\n- Drives in the fast lane")

    def test_without_it_the_detail_reaches_the_model(self):
        self.assertIn("Larkspur", self.ask(self.m, self.u, "Where do I live?", on=False)[0])

    def test_only_the_bad_line_is_removed(self):
        prompt, r = self.ask(self.m, self.u, "Where do I live?")
        self.assertNotIn("Larkspur", prompt); self.assertIn(REDACTED, prompt)
        self.assertIn("peanuts", prompt); self.assertIn("fast lane", prompt); self.assertTrue(r["blocked"])

    def test_old_chat_messages_are_checked_too(self):
        old = [{"role": "user", "content": "I live at 48 Larkspur Lane"}, {"role": "assistant", "content": "Lovely."}]
        prompt, _ = self.ask(self.m, self.u, "Where do I live?", old)
        self.assertNotIn("Larkspur", prompt); self.assertIn("Lovely.", prompt)
        self.assertIn("Larkspur", old[0]["content"])   # the caller's copy is not changed

    def test_the_users_new_message_is_left_alone(self):
        self.assertIn("48 Larkspur Lane", self.ask(self.m, self.u, "My address is 48 Larkspur Lane again")[0])

    def test_another_user_is_not_affected(self):
        other = "t-" + uuid.uuid4().hex[:8]; self.m.save(other, "home_address", "48 Larkspur Lane")
        prompt, r = self.ask(self.m, other, "Where do I live?")
        self.assertIn("Larkspur", prompt); self.assertEqual(r["blocked"], [])


if __name__ == "__main__":
    unittest.main()
