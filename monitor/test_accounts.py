import unittest
import tempfile
import sqlite3
from pathlib import Path
from invite_client import InviteClient,account_summary
from unittest.mock import patch

class Accounts(unittest.TestCase):
    def test_consent_and_fields(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            conn=sqlite3.connect(folder/"accounts.sqlite")
            conn.execute("CREATE TABLE accounts(slot,name,username,state,checked,secret)")
            conn.execute("INSERT INTO accounts VALUES(1,'Lan','lan_test','live',42,'private')")
            conn.commit()
            conn.close()
            self.assertEqual(account_summary(folder)[0]["state"],"saved")
            (folder/"active").touch()
            rows=account_summary(folder)
            self.assertEqual(rows,[dict(slot=1,name="Lan",username="lan_test",state="live",checked=42)])
            sent=[]
            c=InviteClient(sample=lambda:{"online":True},request=lambda p,d,t:sent.append(d))
            c.token="fake"
            c.share_accounts=False
            with patch("invite_client.account_summary",return_value=rows):
                c.heartbeat()
                c.share_accounts=True
                c.heartbeat()
            self.assertNotIn("accounts",sent[0])
            self.assertEqual(sent[1]["accounts"],rows)
