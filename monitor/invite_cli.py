"""Ubuntu read-only monitor using a web-generated invite."""
import getpass
import time
import urllib.error
from invite_client import InviteClient, explain


def main():
    client=InviteClient("vps")
    try:
        client.connect(getpass.getpass("Ma ket noi tu web: "))
    except (OSError,ValueError,KeyError) as exc:
        print(explain(exc));return 1
    print("Da ket noi. Tu gia han khi hoat dong; tu thu lai khi mat mang.")
    try:
        while True:
            try:client.heartbeat()
            except (OSError,ValueError) as exc:
                print(explain(exc))
                if isinstance(exc,urllib.error.HTTPError) and exc.code in (401,404):return 1
                print("Tu thu lai sau 30 giay.",flush=True)
            time.sleep(30)
    except KeyboardInterrupt:return 0


if __name__=="__main__":raise SystemExit(main())
