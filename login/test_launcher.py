import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
import launcher

prefix = "dexter-login://open/"+"a"*64+"/"
uri = prefix+"b"*32+","+"c"*32

class LauncherTest(unittest.TestCase):
    def test_invalid(self):
        for raw in ("", "https://example.com", uri+"?a=1", uri+"/../../", prefix+",".join(["a"*32]*7), uri+' "x'):
            with self.assertRaises(ValueError):
                launcher.profiles(raw)

    def test_storage(self):
        self.assertEqual(len(launcher.profiles(uri)),2)
        self.assertEqual(launcher.profiles(uri),launcher.profiles(uri+","+"c"*32))
        self.assertNotEqual(launcher.profiles(uri),launcher.profiles(uri.replace("a"*64,"d"*64)))

    def test_launch(self):
        with TemporaryDirectory() as tmp, patch.object(launcher,"HOME",Path(tmp)), patch.object(launcher,"browser",return_value="chrome"),patch("launcher.subprocess.Popen") as run:
            launcher.launch(uri,lambda *_:False)
            run.assert_not_called()
            launcher.launch(uri,lambda *_:True)
            calls=[a.args[0] for a in run.call_args_list]
            self.assertEqual(len(calls),2)
            self.assertNotEqual(calls[0][1],calls[1][1])
            for args in calls:
                self.assertEqual(args[-1],"https://web.telegram.org/k/")
