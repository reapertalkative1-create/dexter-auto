"""Real HTTP handler with a simulated Tk shell. Never contacts Telegram."""
import asyncio
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"login"))
import server

async def main():
    async def accept(method):
        assert method in ("qr","phone")
        await asyncio.sleep(.3)
        return True
    async def fake_command(self, action, slot):
        assert action=="add"
        self.note="TEST LOGIN STARTED "+self.method
        await asyncio.sleep(2)
        self.busy=False
        self.note="TEST LOGIN CANCELLED"
    with tempfile.TemporaryDirectory() as d,patch("server.tk.Tk"),patch("server.tk.Label"),patch("server.tk.Button"),patch("server.webbrowser.open",side_effect=lambda *_:print("READY",flush=True)),patch("server.Backend.command",fake_command),patch("telegram_ui.confirm_desktop",accept):
        await server.serve(Path(d))

asyncio.run(main())
