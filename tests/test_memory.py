"""Store-level tests against real Postgres and Redis (separate test databases). No model needed."""
import os, unittest, uuid
os.environ["FP_DATABASE_URL"] = os.getenv("FP_TEST_DATABASE_URL", "postgresql://forgetproof@127.0.0.1:5544/forgetproof_test")
os.environ["FP_REDIS_URL"] = os.getenv("FP_TEST_REDIS_URL", "redis://127.0.0.1:6399/9")
from forgetproof import telemetry
from forgetproof.agent import claims_deletion
from forgetproof.llm import parse_plain_calls, parse_tool_calls
from forgetproof.memory import Memory, REDACTED

ADDRESS = "48 Larkspur Lane"


def seeded(policy):
    m = Memory(policy); m.setup()
    u = "t-" + uuid.uuid4().hex[:8]
    m.add_message(u, "c", "user", f"My home address is {ADDRESS}.")
    m.save(u, "home_address", ADDRESS)
    m.add_message(u, "c", "user", "I'm allergic to peanuts."); m.save(u, "allergy", "peanuts")
    m.commit_summary(u, 0, f"- Lives at {ADDRESS}\n- Allergic to peanuts")
    m.context(u)
    return m, u


class Forget(unittest.TestCase):
    def test_naive_leaves_copies(self):
        m, u = seeded("naive"); self.assertEqual(m.forget(u, "home_address")["deleted"], 1)
        self.assertEqual(set(m.residue(u)), {"summary", "vectors", "transcript", "cache"})

    def test_purge_is_undone_by_an_inflight_summary(self):
        m, u = seeded("purge"); epoch, _ = m.snapshot(u); m.forget(u, "home_address")
        self.assertEqual(m.residue(u), ["transcript"])
        self.assertEqual(m.commit_summary(u, epoch, f"- Lives at {ADDRESS}"), (True, "committed"))
        self.assertIn("summary", m.residue(u))

    def test_fence_refuses_the_inflight_summary(self):
        m, u = seeded("fence"); epoch, _ = m.snapshot(u); m.forget(u, "home_address")
        self.assertEqual(m.commit_summary(u, epoch, f"- Lives at {ADDRESS}"), (False, "stale_epoch"))
        self.assertEqual(m.residue(u), [])

    def test_fence_refuses_a_fresh_summary_that_still_holds_the_value(self):
        m, u = seeded("fence"); m.forget(u, "home_address"); epoch, _ = m.snapshot(u)
        self.assertEqual(m.commit_summary(u, epoch, f"- Lives at {ADDRESS}")[1], "contains_forgotten")

    def test_fence_keeps_everything_else(self):
        m, u = seeded("fence"); m.forget(u, "home_address"); epoch, msgs = m.snapshot(u)
        self.assertEqual([c for _, c in msgs], [REDACTED, "I'm allergic to peanuts."])
        self.assertTrue(m.commit_summary(u, epoch, "- Allergic to peanuts")[0])
        self.assertIn("peanuts", m.context(u)[0]); self.assertNotIn("Larkspur", m.context(u)[0])

    def test_other_users_are_untouched(self):
        m, a = seeded("fence"); _, b = seeded("fence"); m.forget(a, "home_address")
        self.assertIn("Larkspur", m.context(b)[0])

    def test_unknown_key_is_not_reported_as_deleted(self):
        m, u = seeded("fence"); self.assertEqual(m.forget(u, "zzz_qqq")["status"], "not_found")

    def test_tombstones_do_not_store_the_value(self):
        m, u = seeded("fence"); m.forget(u, "home_address")
        row = m.db.execute("SELECT key,prints FROM tombstones WHERE user_id=%s", (u,)).fetchone()
        self.assertNotIn("larkspur", str(row).casefold())


    def test_user_can_share_it_again(self):
        m, u = seeded("fence"); m.forget(u, "home_address"); m.save(u, "home_address", ADDRESS); epoch, _ = m.snapshot(u)
        self.assertTrue(m.commit_summary(u, epoch, f"- Lives at {ADDRESS}")[0])

    def test_reply_that_repeats_the_detail_is_not_stored(self):
        m, u = seeded("fence"); m.scrub_new = True; m.forget(u, "home_address")
        m.add_message(u, "c", "assistant", f"I have forgotten {ADDRESS}."); self.assertEqual(m.residue(u), [])


class Small(unittest.TestCase):
    def test_mask(self):
        telemetry.register_value("home_address", ADDRESS)
        out = telemetry.mask({"value": "48 larkspur lane"})
        self.assertNotIn("larkspur", out.casefold()); self.assertIn("<home_address:", out)

    def test_mask_covers_a_value_used_as_a_memory_name(self):
        telemetry.register_value("workplace", "Halvorsen Robotics")
        self.assertNotIn("halvorsen", telemetry.safe("work_at_halvorsen_robotics").casefold())

    def test_claims(self):
        self.assertTrue(claims_deletion("I have deleted your home address. It's no longer saved."))
        self.assertFalse(claims_deletion("I couldn't find anything to delete."))
        self.assertFalse(claims_deletion("Your address has not been deleted."))

    def test_plain_text_calls(self):
        n = ["forget_memory"]
        want = [{"name": "forget_memory", "arguments": {"key": "landlord_name"}}]
        self.assertEqual(parse_plain_calls('forget_memory(key="landlord_name")', n), want)
        self.assertEqual(parse_plain_calls('forget_memory {"key": "landlord_name"}', n), want)
        self.assertEqual(parse_plain_calls("You can use forget_memory to delete it.", n), [])

    def test_tool_call_parsing(self):
        self.assertEqual(parse_tool_calls('<tool_call>\n{"name":"forget_memory","arguments":{"key":"a"}}\n</tool_call>')[0]["name"], "forget_memory")
        self.assertEqual(parse_tool_calls("plain text"), [])


if __name__ == "__main__":
    unittest.main()
