import asyncio,os,sys,tempfile
from pathlib import Path
from test_local import Controller,Fake,dashboard_url
async def main():
    with tempfile.TemporaryDirectory() as home:
        c=Controller(Path(home),0)
        await c.open(True,Fake)
        try:
            proc=await asyncio.create_subprocess_exec("node",str(Path(__file__).with_name("web_actions.mjs")),env=dict(os.environ,TEST_ORIGIN=c.origin,TEST_KEY=dashboard_url(c.authority).split("#attach/")[1]))
            rc=await asyncio.wait_for(proc.wait(),20)
            if rc:raise SystemExit(rc)
            await asyncio.wait_for(c.exit.wait(),3)
        finally:await c.close()
asyncio.run(main())
