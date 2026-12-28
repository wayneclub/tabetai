"""Exercise the Worker read contract and the same SQL in an empty database."""
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from unittest import TestCase, skipUnless

INDEX = Path(__file__).resolve().parents[1] / "infra/index"
URL = "https://tabelog.com/tokyo/A0000/A000000/00000001/"


class IndexRights(TestCase):
    @skipUnless(shutil.which("node"), "requires node")
    def test_warm_and_conditional_reads(self):
        subprocess.run(["node", str(INDEX / "check.mjs")], check=True, capture_output=True)

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript(subprocess.check_output([sys.executable, str(INDEX / "seed.py")], text=True))
        self.query = (INDEX / "worker.mjs").read_text().split("/* lookup */`")[1].split("`")[0]

    def insert(self):
        self.db.execute("INSERT INTO venues VALUES ('JP','key','Demo','Ginza','tabelog',?)", (URL,))

    def grant(self):
        self.db.execute("""INSERT INTO index_grants
            (market,provider,channel,digest,url,evidence,attribution,starts_at,expires_at,discovery,live_mixing,retention,membership,display)
            VALUES ('JP','tabelog','directory','key',?,'fixture','none-required',1,200,1,0,1,0,1)""", (URL,))

    def read(self, now=100):
        return self.db.execute(self.query, ("JP","key",now)).fetchall()

    def test_empty_by_default_and_scoped(self):
        self.assertEqual(self.db.execute("SELECT count(*) FROM venues").fetchone()[0], 0)
        self.insert()
        self.assertFalse(self.read())
        self.grant()
        self.assertTrue(self.read())
        self.assertFalse(self.read(0))
        self.assertFalse(self.read(200))
        for key, value in (("market","US"), ("channel","web"), ("provider","other"),
                           ("digest","other"), ("url",URL+"other"), ("discovery",0),
                           ("retention",0), ("display",0), ("attribution","logo"), ("revoked_at",90)):
            with self.subTest(key=key):
                self.db.execute("SAVEPOINT change")
                self.db.execute(f"UPDATE index_grants SET {key}=?", (value,))
                self.assertFalse(self.read())
                self.db.execute("ROLLBACK TO change")
                self.db.execute("RELEASE change")

    def test_tombstone_survives_reseed(self):
        self.insert()
        self.grant()
        self.db.execute("UPDATE index_grants SET revoked_at=99")
        self.db.executescript(subprocess.check_output([sys.executable, str(INDEX / "seed.py")], text=True))
        self.assertFalse(self.read())
        self.assertEqual(self.db.execute("SELECT revoked_at FROM index_grants").fetchone()[0],99)
