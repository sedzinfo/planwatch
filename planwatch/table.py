"""What the table of the devices and the one of the Wi-Fi networks have in common."""

from tkinter import ttk

from planwatch.devices import NEW


class Table(ttk.Treeview):
    """A table that a click on a heading sorts. Its columns share its width, and a long text ends with three dots."""

    def __init__(self, parent, app, columns, sorting, **options):
        """Makes the table.

        columns has the heading, the width and the least width at 100% size of each column, by its name. sorting is the
        column that the rows are sorted by at first, and whether backward.
        """
        super().__init__(parent, columns=tuple(columns), show="headings", **options)
        self.app, self.columns, self.sorting = app, columns, sorting
        for name, (heading, width, least) in columns.items():
            self.heading(name, text=heading, anchor="w", command=lambda name=name: self.sort_by(name))
            # A column without a heading has only a sign.
            self.column(name, width=app.scale(width), minwidth=app.scale(least), stretch=bool(heading),
                        anchor="w" if heading else "center")
        self.bind("<Configure>", self.fit_columns)
        self.bind("<ButtonRelease-1>", self.cut_again)

    def fit_columns(self, event):
        """Shares the width of the table between the columns at the start. Later on Tk does that itself."""
        self.bind("<Configure>", self.cut_again)
        scale = self.app.scale
        least = sum(scale(least) for _, _, least in self.columns.values())
        wish = sum(scale(width) for _, width, _ in self.columns.values())
        share = max(0, (event.width - scale(4) - least) / (wish - least))
        for name, (_, width, least) in self.columns.items():
            self.column(name, width=int(scale(least) + share * scale(width - least)))
        self.cut_again()

    def cut_again(self, event=None):
        """Has the texts cut again at the next tick, as the columns can have other widths now."""
        # Tk gives the columns their new widths only when it is idle.
        self.after_idle(setattr, self.app, "next_refresh", 0)

    def cut_text(self, text, column, font):
        """Returns a text as it fits in its column, with three dots if it is cut. Tk would stop in the middle of a letter."""
        room = self.column(column, "width") - self.app.scale(12)
        if font.measure(text) <= room:
            return text
        while text and font.measure(text + "\u2026") > room:
            text = text[:-1]
        return text.rstrip() + "\u2026"

    def sort_by(self, column):
        """Sorts the rows by a column, and the other way round at the second click."""
        self.sorting = (column, not self.sorting[1] if column == self.sorting[0] else False)
        self.app.refresh()

    def fill(self, rows):
        """Shows rows, each with an identifier, its texts by column and a tag. What is chosen stays chosen."""
        self.delete(*set(self.get_children()) - {identifier for identifier, _, _ in rows})
        for place, (identifier, texts, tag) in enumerate(rows):
            if not self.exists(identifier):
                self.insert("", "end", iid=identifier)
            font = self.app.fonts["label" if tag == NEW else "body"]
            self.item(identifier, values=[self.cut_text(texts[name], name, font) for name in self.columns], tags=(tag,))
            if self.index(identifier) != place:
                self.move(identifier, "", place)
        for name, (heading, _, _) in self.columns.items():
            arrow = (" \u25be" if self.sorting[1] else " \u25b4") if name == self.sorting[0] and heading else ""
            self.heading(name, text=heading + arrow)

    def show_row(self, identifier):
        """Scrolls to a row. One that shows only in part is good enough for Tk."""
        self.see(identifier)
        box = self.bbox(identifier)
        if box and box[1] + box[3] > self.winfo_height():
            self.yview_scroll(1, "units")
