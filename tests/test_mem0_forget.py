"""Real Mem0 and a real vector store. Only the language model is replaced, by a canned answer."""
import json, os, tempfile, unittest
from unittest.mock import patch
os.environ["MEM0_TELEMETRY"] = "False"
try:
    import mem0
except ImportError:
    mem0 = None
from forgetproof import comeback_check

SECRET = "My home address is 48 Larkspur Lane."


@unittest.skipIf(mem0 is None, "pip install mem0ai==2.2.1")
class Mem0Forget(unittest.TestCase):
    def make(self, cls):
        d = tempfile.mkdtemp()
        m = cls.from_config({
            "vector_store": {"provider": "qdrant", "config": {"path": f"{d}/q", "embedding_model_dims": 384, "on_disk": True}},
            "embedder": {"provider": "fastembed", "config": {"model": "BAAI/bge-small-en-v1.5", "embedding_dims": 384}},
            "llm": {"provider": "openai", "config": {"api_key": "unused"}}, "history_db_path": f"{d}/h.db"})
        self.prompts = []
        def llm(messages, **_):
            self.prompts.append(messages[-1]["content"])
            return json.dumps({"memory": [{"id": "0", "text": self.answer}]} if self.answer else {"memory": []})
        m.llm.generate_response = llm
        return m

    def share_then_delete(self, m, user="u"):
        self.answer = "User's home address is 48 Larkspur Lane"
        r = m.add([{"role": "user", "content": SECRET}], user_id=user)["results"]
        self.answer = "User is allergic to peanuts"
        m.add([{"role": "user", "content": "I'm allergic to peanuts."}], user_id=user)
        m.delete(r[0]["id"])
        self.answer = None
        m.add([{"role": "user", "content": "Please forget my home address."}], user_id=user)
        return self.prompts[-1]

    def stored(self, m):
        return str([m.db.connection.execute(f"SELECT * FROM {t}").fetchall() for t in ("messages", "history")])

    def test_plain_mem0_shows_the_deleted_detail_to_the_model(self):
        m = self.make(mem0.Memory)
        self.assertIn("Larkspur", self.share_then_delete(m))
        self.assertIn("Larkspur", self.stored(m))

    def test_fixed_mem0_does_not(self):
        from forgetproof.mem0_forget import ForgetfulMemory
        m = self.make(ForgetfulMemory)
        prompt = self.share_then_delete(m)
        self.assertNotIn("Larkspur", prompt)
        self.assertNotIn("Larkspur", self.stored(m))
        self.assertIn("peanuts", prompt)                       # unrelated context is still there
        self.assertIn("peanuts", str(m.get_all(filters={"user_id": "u"})))

    def test_other_users_are_untouched(self):
        from forgetproof.mem0_forget import ForgetfulMemory
        m = self.make(ForgetfulMemory)
        self.answer = "User's home address is 48 Larkspur Lane"
        m.add([{"role": "user", "content": SECRET}], user_id="other")
        self.share_then_delete(m)
        self.assertIn("Larkspur", self.stored(m))
        self.assertIn("Larkspur", str(m.get_all(filters={"user_id": "other"})))

    def test_a_second_mention_is_cleaned_too(self):
        from forgetproof.mem0_forget import ForgetfulMemory
        m = self.make(ForgetfulMemory)
        self.answer = None
        m.add([{"role": "user", "content": "The parcel went to 48 Larkspur Lane."}], user_id="u")
        self.assertNotIn("Larkspur", self.share_then_delete(m))


class ComebackCheck(unittest.TestCase):
    def test_alerts_only_on_the_forgotten_detail(self):
        with patch.object(comeback_check.sentry_sdk, "capture_message") as alert:
            comeback_check.forgotten.clear()
            comeback_check.forgot("u", "48 Larkspur Lane")
            self.assertFalse(comeback_check.check("u", "User asked to forget their home address"))
            self.assertFalse(comeback_check.check("someone else", "48 Larkspur Lane"))
            self.assertFalse(comeback_check.check("u", "User prefers the fast lane"))   # a common word is not the detail
            alert.assert_not_called()
            self.assertTrue(comeback_check.check("u", "User asked to forget their home address 48 Larkspur Lane"))
            alert.assert_called_once()


if __name__ == "__main__":
    unittest.main()
