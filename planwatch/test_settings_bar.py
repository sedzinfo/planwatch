"""Tests of the settings, with the hidden window and made-up devices. Run them with
`python -m unittest planwatch.test_settings_bar` in the top folder of the repository."""

import csv
from unittest import mock

from planwatch.demo import CONNECTION, make_registry
from planwatch.devices import LOG
from planwatch.fakes import FOUND, LATER, WindowTest
from planwatch.settings_bar import CHOICES
from planwatch.theme import THEMES
from planwatch.watch import CHECKS


class TestSettingsBar(WindowTest):
    def test_the_menu_of_the_checks(self):
        self.app.watch.checks, self.app.watch.next_checks = {name: name for name in CHECKS}, dict.fromkeys(CHECKS, 0)
        self.scan(FOUND, answer=False)
        self.registry.remarks["x"] = {"servers": "old"}
        menu = self.app.settings_bar.choices_button.nametowidget(self.app.settings_bar.choices_button.cget("menu"))
        labels = [menu.entrycget(number, "label") for number in range(menu.index("end") + 1)]
        self.assertEqual(labels, [text for _, text in CHOICES])
        for on in (False, True):
            for number, (name, _) in enumerate(CHOICES):
                menu.invoke(number)
                with self.subTest(name, on=on):
                    self.assertEqual((self.registry.settings[name], self.app.watch.is_on(name)), (on, on))
            # What the checks found before is forgotten, and only the trap ports tell right away that they are there.
            remarks = [text for texts in self.registry.remarks.values() for text in texts.values() if text]
            self.assertEqual((self.trap.own, len(remarks)), (CONNECTION.ip, 1) if on else ("", 0))
            self.assertEqual(set(self.app.watch.next_checks.values()), {0})
            self.app.watch.next_checks = dict.fromkeys(CHECKS, 5)
        # What was chosen is kept.
        registry = make_registry()
        registry.settings["wifi"] = False
        self.start(registry)
        self.assertEqual([self.app.settings_bar.choices[name].get() for name, _ in CHOICES], [True, False, True])

    def test_the_log_file(self):
        log = self.folder / "log.csv"
        self.scan(FOUND)
        for answer, on in (("", False), (str(log), True)):
            self.app.settings_bar.ask_log_file = lambda answer=answer: answer
            self.app.settings_bar.switches["log"].turn()
            with self.subTest(answer):
                self.assertEqual((self.app.settings_bar.switches["log"].value, bool(self.registry.settings.get("log"))), (on, on))
        self.assertEqual(self.get_text(self.app.settings_bar.log_text), str(log))
        self.scan(LATER)
        with open(log, encoding="utf-8-sig", newline="") as file:
            rows = list(csv.DictReader(file))
        self.assertEqual([row["event"] for row in rows], ["log started", *["online"] * 11, "new device"])
        self.app.settings_bar.switches["log"].turn()
        self.assertEqual(self.registry.settings["log"], "")

    def test_a_file_that_is_no_log_stays_as_it_is(self):
        other = self.folder / "data.csv"
        other.write_text("name,age\n", encoding="utf-8")
        self.app.settings_bar.ask_log_file = lambda: str(other)
        with mock.patch("planwatch.settings_bar.messagebox.showerror") as shown:
            self.app.settings_bar.switches["log"].turn()
        self.assertEqual(shown.call_count, 1)
        self.assertFalse(self.app.settings_bar.switches["log"].value)
        self.assertEqual(other.read_text(encoding="utf-8"), "name,age\n")

    def test_a_log_that_is_open_in_excel(self):
        self.registry.settings["log"] = str(self.folder)
        self.registry.record("started")
        self.app.refresh()
        self.assertIn("1 rows wait" if len(self.registry.unwritten) == 1 else "rows wait", self.get_text(self.app.settings_bar.log_text))

    def test_the_log_has_the_columns_that_the_readme_names(self):
        self.assertEqual(LOG, ("time", "event", "name", "ip", "mac", "manufacturer", "model", "type", "trust", "note"))

    def test_the_theme_is_kept(self):
        theme = self.app.theme
        self.app.settings_bar.switches["dark"].turn()
        self.assertNotEqual(self.app.theme, theme)
        self.assertEqual(self.registry.settings["theme"], self.app.theme)
        self.assertEqual(self.app.root.cget("bg"), THEMES[self.app.theme]["page"])
