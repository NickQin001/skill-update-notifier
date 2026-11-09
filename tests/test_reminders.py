import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"skill-update-notifier/scripts"))
import reminders as r
import codex_hook as h


class ReminderTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.local=self.root/"skill"
        self.local.mkdir()
        (self.local/"SKILL.md").write_bytes(b"local private text")
        self.db=self.root/"state.sqlite3"
        self.store=r.Store(self.db)
        # Fixture URLs are not contacted; fetcher is explicit synthetic data.
        self.config={"id":"demo","path":str(self.local),"kind":"github","repo":"https://github.com/example/skills",
                     "subdir":"demo","baseline":"a"*40,"source_confirmed":True}
        self.store.register(self.config,1)
        self.session=hashlib.sha256(b"synthetic-session").hexdigest()
        self.calls=0
        self.target="b"*64
        self.state="upstream_changed"

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def fetch(self,config):
        self.calls+=1
        return {"mode":"public_only","local_compared":False,"status":self.state,"target_content_id":self.target,"target_commit":"b"*40,"target_version":None,
                "message":"内容已更新，版本号未提供","upstream_changes":{"added":[],"removed":[],"modified":["SKILL.md"]},
                "local_vs_target":None}

    def task(self,now):
        t=self.store.start(self.session)
        self.store.used(t,"demo",now,actual_use=True,named_by_user=True,fetcher=self.fetch)
        return t

    def offer(self,now):
        return self.store.finish(self.task(now),now+1,completed=True)

    def test_explicit_use_and_completion_required(self):
        task=self.store.start(self.session)
        with self.assertRaises(r.Refused): self.store.used(task,"demo",10,fetcher=self.fetch)
        self.assertEqual(self.calls,0)
        with self.assertRaises(r.Refused): self.store.finish(task,11)
        self.assertEqual(h.handle({"hook_event_name":"Stop","session_id":"synthetic-session"},self.db),{})

    def test_count_once_and_resume_task(self):
        task=self.task(10)
        self.store.used(task,"demo",11,actual_use=True,named_by_user=True,fetcher=self.fetch)
        self.assertEqual(self.store.start(self.session),task)
        self.assertEqual(self.store.status(12)[0]["observed_tasks_30d"],1)
        self.assertEqual(self.calls,1)
        self.assertIn("不保证完整覆盖",self.store.status(12)[0]["classification"])

    def test_only_finish_shows_offer(self):
        task=self.task(10)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM offers").fetchone()[0],0)
        offers=self.store.finish(task,11,completed=True)
        self.assertEqual(len(offers),1)
        self.assertEqual(offers[0]["default"],"A")
        self.assertEqual((self.local/"SKILL.md").read_bytes(),b"local private text")

    def test_five_postponements_then_new_content(self):
        for i in range(5):
            offers=self.offer(10+i*90000)
            self.assertEqual(len(offers),1)
            self.store.respond(offers[0]["offer"],"later",12+i*90000)
        self.assertEqual(self.offer(10+5*90000),[])
        self.target="c"*64
        self.assertEqual(len(self.offer(10+6*90000)),1)

    def test_skip_current_keeps_checking_next_content(self):
        offer=self.offer(10)[0]
        self.store.respond(offer["offer"],"skip",12)
        self.assertEqual(self.offer(90010),[])
        self.assertEqual(self.calls,2)
        self.target="c"*64
        self.assertEqual(len(self.offer(180010)),1)

    def test_no_response_does_not_count(self):
        offer=self.offer(10)[0]
        self.store.respond(offer["offer"],"no_response",12)
        self.assertEqual(self.store.db.execute("SELECT declines FROM reminders").fetchone()[0],0)

    def test_off_blocks_automatic_network_manual_reopens(self):
        offer=self.offer(10)[0]
        result=self.store.respond(offer["offer"],"off",12)
        self.assertEqual(result["message"],r.OFF_TEXT)
        self.assertEqual(self.offer(90010),[])
        self.assertEqual(self.calls,1)
        self.store.check("demo",90020,manual=True,fetcher=self.fetch)
        self.assertEqual(self.calls,2)
        self.assertIsNotNone(self.store.manual_offer("demo",90020))

    def test_preferences_inherit_and_restore(self):
        self.store.set_pref("*","automatic",False)
        self.assertFalse(self.store.pref("demo","automatic"))
        self.store.set_pref("demo","automatic",True)
        self.assertTrue(self.store.pref("demo","automatic"))
        self.store.set_pref("demo","automatic",None)
        self.assertFalse(self.store.pref("demo","automatic"))

    def test_period_and_reuse_are_independent(self):
        self.store.set_pref("demo","remind_seconds",10)
        self.assertEqual(len(self.offer(10)),1)
        self.assertEqual(len(self.offer(30)),1)
        self.assertEqual(self.calls,1)
        self.assertEqual(self.offer(35),[])

    def test_failure_suppresses_old_cached_offer(self):
        self.offer(10)
        def fail(config): raise r.checker.CheckError("do not leak detail")
        self.assertEqual(self.store.check("demo",90000,manual=True,fetcher=fail)["status"],"check_failed")
        task=self.store.start(self.session)
        self.store.used(task,"demo",90001,actual_use=True,named_by_user=True,fetcher=self.fetch)
        self.assertEqual(self.store.finish(task,90002,completed=True),[])

    def test_public_offer_does_not_read_changed_local_files(self):
        task=self.task(10)
        (self.local/"SKILL.md").write_bytes(b"edited")
        with patch.object(r.checker,"read_local",side_effect=AssertionError("local read forbidden")):
            offers=self.store.finish(task,11,completed=True)
        self.assertEqual(len(offers),1)
        self.assertIsNone(offers[0]["report"]["local_vs_target"])

    def test_observation_does_not_erase_pending_update(self):
        self.offer(10)
        self.state="upstream_unchanged"
        self.assertEqual(len(self.offer(90010)),1)

    def test_missing_source_no_network_or_usage(self):
        task=self.store.start(self.session)
        result=self.store.used(task,"unregistered",10,actual_use=True,named_by_user=True,fetcher=self.fetch)
        self.assertEqual(result["status"],"source_unknown")
        self.assertEqual(self.calls,0)

    def test_stop_requires_completed_task_and_no_repeat(self):
        task=self.task(10)
        event={"hook_event_name":"Stop","session_id":"synthetic-session"}
        self.assertEqual(h.handle(event,self.db),{})
        self.store.finish(task,11,completed=True)
        with patch.object(h.time,"time",return_value=12):
            self.assertEqual(h.handle(event,self.db)["decision"],"block")
        self.assertEqual(h.handle(event,self.db),{})

    def test_hook_does_not_store_prompt_or_raw_session(self):
        event={"hook_event_name":"UserPromptSubmit","session_id":"RAW_SESSION_SENTINEL","prompt":"PRIVATE_PROMPT_SENTINEL","transcript_path":"PRIVATE_PATH_SENTINEL"}
        result=h.handle(event,self.db)
        self.assertIn("additionalContext",result["hookSpecificOutput"])
        text=json.dumps(result)
        for marker in ("RAW_SESSION_SENTINEL","PRIVATE_PROMPT_SENTINEL","PRIVATE_PATH_SENTINEL"):
            self.assertNotIn(marker,text)
            self.assertNotIn(marker.encode(),self.db.read_bytes())

    def test_stale_reply_rejected_and_choices_persist(self):
        first=self.offer(10)[0]
        self.target="c"*64
        second=self.offer(90010)[0]
        with self.assertRaises(r.Refused): self.store.respond(first["offer"],"skip",90012)
        self.store.respond(second["offer"],"skip",90013)
        self.store.close()
        self.store=r.Store(self.db)
        self.assertEqual(self.offer(180010),[])

    def test_B_never_executes_update(self):
        offer=self.offer(10)[0]
        result=self.store.respond(offer["offer"],"B",12)
        self.assertFalse(result["updates_performed"])
        self.assertEqual((self.local/"SKILL.md").read_bytes(),b"local private text")

    def test_cancel_does_not_remind(self):
        task=self.task(10)
        self.store.cancel(task)
        self.assertEqual(h.handle({"hook_event_name":"Stop","session_id":"synthetic-session"},self.db),{})
        self.assertNotEqual(self.store.start(self.session),task)

    def test_pending_refreshes_public_metadata_without_local_claims(self):
        self.offer(10)
        self.state="upstream_unchanged"
        def changed(config):
            result=self.fetch(config)
            result["target_version"]="0.3.0"
            return result
        (self.local/"custom.txt").write_bytes(b"new customization")
        task=self.store.start(self.session)
        self.store.used(task,"demo",90010,actual_use=True,named_by_user=True,fetcher=changed)
        result=self.store.finish(task,90011,completed=True)[0]
        self.assertIsNone(result["report"]["local_vs_target"])
        self.assertEqual(result["report"]["target_version"],"0.3.0")
        self.assertEqual(result["report"]["upstream_changes"]["modified"],["SKILL.md"])

    def test_stop_does_not_interrupt_new_task_or_show_legacy_cache(self):
        self.offer(10)
        new_task=self.store.start(self.session)
        event={"hook_event_name":"Stop","session_id":"synthetic-session"}
        with patch.object(h.time,"time",return_value=12):
            self.assertEqual(h.handle(event,self.db),{})
            self.store.cancel(new_task)
            self.store.db.execute("UPDATE checks SET local_hash='legacy-local-hash'")
            self.assertEqual(h.handle(event,self.db),{})

    def test_network_does_not_lock_preferences_and_off_discards_result(self):
        def concurrent(config):
            other=r.Store(self.db)
            try:
                result=other.check("demo",11,fetcher=lambda _:self.fail("duplicate fetch"))
                self.assertEqual(result["status"],"check_in_progress")
                other.set_pref("demo","automatic",False)
            finally: other.close()
            return self.fetch(config)
        self.assertEqual(self.store.check("demo",10,fetcher=concurrent)["status"],"manual_only")
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM pending").fetchone()[0],0)

    def test_last_observed_includes_older_than_usage_window(self):
        self.task(10)
        result=self.store.status(40*86400)[0]
        self.assertEqual(result["last_observed"],10)
        self.assertEqual(result["observed_tasks_30d"],0)


if __name__=="__main__": unittest.main()
