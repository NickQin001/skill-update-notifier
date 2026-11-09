"""Acceptance regressions: first reminder originates from a manual check.

Uses synthetic data and a temporary SQLite database, never the installed state.
These tests reproduce a regression in the installed build and protect its draft fix.
"""
import test_reminders as fixtures
import unittest


class ManualFirstChoiceTests(unittest.TestCase):
    setUp=fixtures.ReminderTests.setUp
    tearDown=fixtures.ReminderTests.tearDown
    fetch=fixtures.ReminderTests.fetch
    task=fixtures.ReminderTests.task
    offer=fixtures.ReminderTests.offer
    def first_manual(self):
        self.store.check("demo",10,manual=True,fetcher=self.fetch)
        return self.store.manual_offer("demo",10)

    def test_first_manual_skip_survives_reopen_and_suppresses_same_target(self):
        offer=self.first_manual()
        self.store.respond(offer["offer"],"skip",12)
        self.store.close()
        import reminders
        self.store=reminders.Store(self.db)
        self.assertEqual(self.offer(90010),[],"Manual skip must suppress the same target after restart")

    def test_first_manual_later_counts_towards_five(self):
        offer=self.first_manual()
        self.store.respond(offer["offer"],"later",12)
        for index in range(1,5):
            now=10+index*90000
            automatic=self.offer(now)
            self.assertEqual(len(automatic),1)
            self.store.respond(automatic[0]["offer"],"later",now+2)
        self.assertEqual(self.offer(450010),[],"One manual plus four automatic postponements must reach five")

    def test_first_manual_off_stops_automatic_fetch(self):
        offer=self.first_manual()
        self.store.respond(offer["offer"],"off",12)
        self.assertEqual(self.offer(90010),[])
        self.assertEqual(self.calls,1)


if __name__=="__main__":unittest.main()
