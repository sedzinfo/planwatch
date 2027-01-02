"""The looks of the window: its colors, its fonts, and the styles of its buttons, tables and scroll bars."""

# The colors of pgpuzzles, with those that only the tables and the graph need.
THEMES = {
    "dark": {
        "page": "#1b1e28", "card": "#252a36", "line": "#323848", "button": "#343a49", "press": "#434a5e",
        "track": "#3a4052", "knob": "#1b1e28", "text": "#eceef4", "muted": "#9aa1b5", "accent": "#f5c542",
        "on_accent": "#1b1e28", "choice": "#3a4260", "good": "#63d297", "bad": "#ff8a80", "known": "#5b9dff",
    },
    "light": {
        "page": "#dfe3ec", "card": "#f7f8fb", "line": "#cfd5e1", "button": "#d5dae6", "press": "#c3cada",
        "track": "#b9c0cf", "knob": "#ffffff", "text": "#1c2030", "muted": "#565e73", "accent": "#c2410c",
        "on_accent": "#ffffff", "choice": "#cdd8f3", "good": "#2b7a3e", "bad": "#c0262d", "known": "#2563eb",
    },
}
# The fonts by their name: the size in pixels at 100% size, and the weight.
FONTS = {
    "title": (22, "bold"), "big": (17, "bold"), "label": (12, "bold"), "body": (13, "normal"), "small": (12, "normal"),
}


def set_styles(style, colors, fonts, scale, dark):
    """Gives the tables, the buttons, the fields and the scroll bars their looks.

    style is a ttk.Style, colors are those of a theme, fonts has the fonts by the names in FONTS, and scale returns a length
    in pixels.
    """
    c, s = colors, scale
    style.configure("Treeview", background=c["card"], fieldbackground=c["card"], foreground=c["text"],
                    bordercolor=c["line"], lightcolor=c["line"], darkcolor=c["line"], font=fonts["body"],
                    rowheight=s(28))
    # The text of a chosen row keeps its color, so that a device that is not trusted stays red.
    style.map("Treeview", background=[("selected", c["choice"])], foreground=[])
    style.configure("Treeview.Heading", background=c["button"], foreground=c["text"], font=fonts["label"],
                    bordercolor=c["button"], lightcolor=c["button"], darkcolor=c["button"], relief="flat",
                    padding=(s(2), s(5)))
    style.map("Treeview.Heading", background=[("active", c["press"])])
    for name, back, front, over in (("TButton", "button", "text", "press"), ("Accent.TButton", "accent", "on_accent", "accent"),
                                    ("Filter.TButton", "button", "text", "press"), ("Chosen.TButton", "choice", "text", "choice")):
        style.configure(name, background=c[back], foreground=c[front], bordercolor=c[back], lightcolor=c[back],
                        darkcolor=c[back], focuscolor=c[front], relief="flat", padding=(s(12), s(5)),
                        font=fonts["body"])
        style.map(name, background=[("disabled", c["line"]), ("pressed", c[over]), ("active", c[over])],
                  foreground=[("disabled", c["muted"])], bordercolor=[("focus", c["text"])])
    # The filters are only as wide as their text.
    for name in ("Filter.TButton", "Chosen.TButton"):
        style.configure(name, width=-5)
    style.configure("TMenubutton", background=c["button"], foreground=c["text"], bordercolor=c["button"],
                    lightcolor=c["button"], darkcolor=c["button"], arrowcolor=c["text"], relief="flat",
                    arrowsize=s(5), padding=(s(12), s(5)), font=fonts["body"])
    style.map("TMenubutton", background=[("active", c["press"])], bordercolor=[("focus", c["text"])])
    style.configure("TEntry", fieldbackground=c["page"] if dark else "#ffffff", foreground=c["text"],
                    insertcolor=c["text"], bordercolor=c["line"], lightcolor=c["line"], darkcolor=c["line"],
                    selectbackground=c["choice"], selectforeground=c["text"], padding=(s(6), s(4)))
    style.map("TEntry", bordercolor=[("focus", c["muted"])], lightcolor=[("focus", c["muted"])],
              foreground=[("disabled", c["muted"])], fieldbackground=[("disabled", c["card"])])
    style.configure("Vertical.TScrollbar", background=c["track"], troughcolor=c["card"], bordercolor=c["card"],
                    lightcolor=c["track"], darkcolor=c["track"], arrowcolor=c["text"], relief="flat", gripcount=0,
                    arrowsize=s(13))
    style.map("Vertical.TScrollbar", background=[("disabled", c["card"]), ("active", c["press"])],
              arrowcolor=[("disabled", c["card"])], lightcolor=[("disabled", c["card"])], darkcolor=[("disabled", c["card"])])
