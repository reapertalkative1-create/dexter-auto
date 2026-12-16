import os
import time
import unittest


@unittest.skipUnless(os.environ.get("DEXTER_GUI_TEST") == "1", "Requires graphical display")
class GuiTests(unittest.TestCase):
    def test_two_buttons_and_automatic_code(self):
        import tkinter as tk
        from agent_gui import App
        class Fake:
            def __init__(self):
                self.count = 0
            def generate(self):
                self.count += 1
                return f"{self.count:032x}", time.time()*1000+600000, ""
            def heartbeat(self):
                return {"online":True,"latency_ms":2,"cpu_percent":10,"ram_percent":30}
        root = tk.Tk()
        fake = Fake()
        app = App(root, fake)
        try:
            def wait(predicate):
                until = time.monotonic()+5
                while not predicate() and time.monotonic()<until:
                    root.update()
                    time.sleep(.01)
                self.assertTrue(predicate())
            def widgets(w):
                return [w]+[x for child in w.winfo_children() for x in widgets(child)]
            wait(lambda: bool(app.code) and str(app.copy_button["state"]) == "normal")
            labels = sorted(w.cget("text") for w in widgets(root) if isinstance(w,tk.Button))
            self.assertEqual(labels, sorted(["Sao chép mã", "Tạo mã mới"]))
            self.assertEqual(fake.count, 1)
            app.copy_button.invoke()
            self.assertEqual(root.clipboard_get(), app.code)
            app.new_button.invoke()
            wait(lambda: fake.count==2 and bool(app.code) and str(app.copy_button["state"])=="normal")
            self.assertEqual(app.code, f"{2:032x}")
        finally:
            app.close()
