import unittest
from invite_client import InviteClient, normalize_code


class InviteClientTests(unittest.TestCase):
    def test_100_cycles(self):
        for i in range(100):
            calls=[]
            code=f"{i:032x}"
            def request(path,payload,token=""):
                calls.append((path,payload,token))
                return {"id":"a"*64,"agent_token":"b"*64} if path=="claim" else {"ok":True}
            client=InviteClient(request=request,sample=lambda:{"online":True})
            client.connect(code)
            self.assertEqual(calls[0],("claim",{"code":code,"mode":"windows"},""))
            client.heartbeat()
            self.assertEqual(calls[-1][2],"b"*64)
            client.disconnect()
            self.assertFalse(client.token)
    def test_validation(self):
        for code in ("", "a"*31, "g"*32):
            with self.assertRaises(ValueError):normalize_code(code)
