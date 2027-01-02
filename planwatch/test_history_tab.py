"""Tests of the tab of the history, with the hidden window and made-up devices. Run them with
`python -m unittest planwatch.test_history_tab` in the top folder of the repository."""

from planwatch.devices import UNTRUSTED
from planwatch.fakes import WindowTest


class TestHistoryTab(WindowTest):
    def test_the_history_shows_the_newest_first(self):
        self.app.filter_buttons["history"].invoke()
        rows = [self.app.history_tab.table.item(row, "values") for row in self.app.history_tab.table.get_children()]
        self.assertEqual([row[1] for row in rows], ["risky port opened", "new device", "started"])
        # What was worth a warning is red.
        self.assertEqual(self.app.history_tab.table.item(self.app.history_tab.table.get_children()[0], "tags"), (UNTRUSTED,))
        self.app.query.set("telnet")
        rows = self.app.history_tab.table.get_children()
        self.assertEqual(len(rows), 1)
        # A click on a line shows its device.
        self.app.history_tab.table.selection_set(rows)
        self.app.history_tab.choose_from_history(None)
        self.assertEqual(self.get_text(self.app.details.chosen_name), "IP camera")

    def test_a_long_history_shows_its_newest_500_lines_and_the_search_finds_the_others(self):
        for number in range(600):
            self.registry.record("error", note=f"number {number}")
        self.app.filter_buttons["history"].invoke()
        table = self.app.history_tab.table
        rows = table.get_children()
        self.assertEqual((len(rows), table.set(rows[0], "text"), table.set(rows[-1], "text")), (500, "number 599", "number 100"))
        self.app.query.set("telnet")
        self.assertEqual([table.set(row, "what") for row in table.get_children()], ["risky port opened"])
