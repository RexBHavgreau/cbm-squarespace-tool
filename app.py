"""
CBM Article Converter
Version 1.10.0

A small window: choose an article, convert it, read what happened.
Works on Windows and macOS. Nothing to install beyond the app itself.
"""
import copy
import pathlib
import sys
import threading
import tkinter as tk
import uuid
from tkinter import filedialog, messagebox, scrolledtext, ttk

import core


# ----------------------------------------------------------------- dialogs --

class GuideWindow(tk.Toplevel):
    """Read one of the bundled documents without leaving the app."""

    def __init__(self, parent, title, text):
        super().__init__(parent)
        self.title(title)
        self.minsize(640, 520)
        self.transient(parent)
        box = scrolledtext.ScrolledText(self, wrap="word", font="TkFixedFont",
                                        padx=14, pady=12)
        box.pack(fill="both", expand=True)
        box.insert("1.0", text)
        box.configure(state="disabled")
        tk.Button(self, text="Close", width=10, command=self.destroy).pack(pady=10)
        self.geometry(f"+{parent.winfo_rootx() + 50}+{parent.winfo_rooty() + 40}")


class CopyWindow(tk.Toplevel):
    """Show generated text with a button that puts it on the clipboard."""

    def __init__(self, parent, title, text, note=""):
        super().__init__(parent)
        self.title(title)
        self.minsize(680, 520)
        self.transient(parent)
        self.text = text
        # Beside the text, never in it: only the text is copied.
        tk.Label(self, text=note, anchor="w", justify="left", fg="#555",
                 wraplength=640).pack(fill="x", padx=18, pady=(14, 8))
        box = scrolledtext.ScrolledText(self, wrap="none", font="TkFixedFont",
                                        padx=12, pady=10)
        box.pack(fill="both", expand=True)
        box.insert("1.0", text)
        box.configure(state="disabled")
        row = tk.Frame(self)
        row.pack(fill="x", pady=10)
        self.copied = tk.Label(row, text="", fg="#2a7")
        self.copied.pack(side="left", padx=18)
        tk.Button(row, text="Close", width=10, command=self.destroy).pack(side="right", padx=18)
        tk.Button(row, text="Copy all", width=12, command=self.copy).pack(side="right")
        self.geometry(f"+{parent.winfo_rootx() + 40}+{parent.winfo_rooty() + 30}")

    def copy(self):
        self.clipboard_clear()
        self.clipboard_append(self.text)
        self.copied.configure(text="Copied.")


class PicturePlacer(tk.Toplevel):
    """
    Paste the address of each uploaded picture and put them into the article.

    An address cannot be known before the picture is uploaded, so this is a
    second pass rather than something the conversion can do.
    """

    def __init__(self, parent, path, text, waiting, say):
        super().__init__(parent)
        self.path, self.text, self.say = path, text, say
        self.title("Place the pictures")
        self.transient(parent)
        tk.Label(self, text=path.name, font=("Helvetica", 11, "bold"),
                 anchor="w").pack(fill="x", padx=18, pady=(16, 2))
        tk.Label(self, anchor="w", justify="left", fg="#666", wraplength=560,
                 text=("Upload each picture to the site, copy its address, and "
                       "paste it here. Leave one blank to keep its marker for "
                       "now.")).pack(fill="x", padx=18, pady=(0, 10))
        self.fields = {}
        for item in waiting:
            line = tk.Frame(self)
            line.pack(fill="x", padx=18, pady=3)
            label = item["file"] + ("" if item["alt"] else "   (no alt text)")
            tk.Label(line, text=label, width=28, anchor="w",
                     fg="#333" if item["alt"] else "#A8442A").pack(side="left")
            var = tk.StringVar()
            tk.Entry(line, textvariable=var, width=52).pack(side="left")
            self.fields[item["file"]] = var
        foot = tk.Frame(self)
        foot.pack(fill="x", padx=18, pady=14)
        tk.Button(foot, text="Close", width=9, command=self.destroy).pack(side="right")
        tk.Button(foot, text="Place them", width=12,
                  command=self.place).pack(side="right", padx=8)
        self.geometry(f"+{parent.winfo_rootx() + 40}+{parent.winfo_rooty() + 50}")

    def place(self):
        addresses = {name: var.get() for name, var in self.fields.items()}
        if not any(a.strip() for a in addresses.values()):
            messagebox.showwarning("Nothing to place",
                                   "No addresses have been pasted in.")
            return
        done, placed, left = core.place_pictures(self.text, addresses)
        target = self.path.with_name(self.path.stem + " (with pictures)"
                                     + self.path.suffix)
        target.write_bytes(done.replace("\r\n", "\n")
                           .replace("\n", "\r\n").encode("utf-8"))
        self.say("")
        self.say(f"Placed {placed} picture(s); {left} still waiting.")
        self.say(f"    wrote {target.name}")
        self.destroy()


class CardBuilder(tk.Toplevel):
    """
    Build the HTML for one card on a profile page: an article on this site,
    an article published elsewhere, or a book. The address is enough: the
    rest is looked up, and can be edited before the card is made.
    """

    FIELDS = [("title", "Title"), ("where", "From"), ("date", "Date"),
              ("excerpt", "Excerpt"), ("image", "Image address")]

    def __init__(self, parent, say):
        super().__init__(parent)
        self.say = say
        self.title("Build a card")
        self.resizable(False, False)
        self.transient(parent)
        tk.Label(self, text="Address", anchor="w",
                 font=("Helvetica", 11, "bold")).pack(fill="x", padx=18, pady=(16, 2))
        self.url = tk.StringVar()
        row = tk.Frame(self)
        row.pack(fill="x", padx=18)
        tk.Entry(row, textvariable=self.url, width=52).pack(side="left")
        self.lookup_btn = tk.Button(row, text="Look up", width=9, command=self.lookup)
        self.lookup_btn.pack(side="left", padx=8)
        tk.Label(self, anchor="w", fg="#666", justify="left", wraplength=470,
                 text=("An article or video on this site, one anywhere else "
                       "(YouTube and Vimeo included), or a book's Amazon link. "
                       "Looking it up fills in the rest. "
                       "Anything can be edited before the card is built, and a "
                       "blank field is simply left out.")).pack(fill="x", padx=18, pady=(4, 8))

        self.kind = tk.StringVar(value="site")
        kinds = tk.Frame(self)
        kinds.pack(fill="x", padx=18, pady=(0, 6))
        for value, text in core.CARD_KINDS:
            tk.Radiobutton(kinds, text=text, value=value, variable=self.kind,
                           command=self.sync).pack(side="left", padx=(0, 10))
        self.video = tk.BooleanVar(value=False)
        self.video_box = tk.Checkbutton(kinds, text="Video", variable=self.video)
        self.video_box.pack(side="left", padx=(10, 0))

        self.entries, self.fields = {}, {}
        for key, label in self.FIELDS:
            line = tk.Frame(self)
            line.pack(fill="x", padx=18, pady=2)
            tk.Label(line, text=label, width=14, anchor="w").pack(side="left")
            var = tk.StringVar()
            self.fields[key] = tk.Entry(line, textvariable=var, width=48)
            self.fields[key].pack(side="left")
            self.entries[key] = var
        tk.Label(self, anchor="w", justify="left", fg="#666", wraplength=470,
                 text=("From is the publication's name, or Book. It is shown "
                       "before the date, and only on cards for things published "
                       "elsewhere, which open in a new tab.")
                 ).pack(fill="x", padx=18, pady=(2, 0))
        self.first_on_page = tk.BooleanVar(value=True)
        tk.Checkbutton(self, anchor="w", variable=self.first_on_page,
                       text="First card on this page"
                       ).pack(fill="x", padx=18, pady=(8, 0))
        tk.Label(self, anchor="w", justify="left", fg="#666", wraplength=470,
                 text=("The first card brings the wrapper the others sit "
                       "inside. Paste a later card within that wrapper, before "
                       "its closing tag.")).pack(fill="x", padx=18)
        foot = tk.Frame(self)
        foot.pack(fill="x", padx=18, pady=14)
        tk.Button(foot, text="Close", width=9, command=self.destroy).pack(side="right")
        tk.Button(foot, text="Build", width=9, command=self.build).pack(side="right", padx=8)
        self.sync()
        self.geometry(f"+{parent.winfo_rootx() + 50}+{parent.winfo_rooty() + 60}")

    def sync(self):
        """From means nothing on a card for this site, so it is shut off there;
        a book is labelled Book unless something else has been typed, and is
        never a video."""
        kind = self.kind.get()
        self.fields["where"].configure(state="disabled" if kind == "site" else "normal")
        self.video_box.configure(state="disabled" if kind == "book" else "normal")
        if kind == "book" and not self.entries["where"].get().strip():
            self.entries["where"].set("Book")

    def lookup(self):
        """Looked up away from the window, which would otherwise freeze while
        a slow site answers. The thread only leaves its answer; the window
        collects it, since Tk must not be called from another thread."""
        address = self.url.get()
        self.lookup_btn.configure(state="disabled", text="Looking…")
        answer = []

        def work():
            try:
                answer.append(core.fetch_card(address))
            except Exception as exc:                      # noqa: BLE001
                answer.append(exc)

        def collect():
            if not self.winfo_exists():
                return
            if answer:
                self.looked_up(answer[0])
            else:
                self.after(100, collect)

        threading.Thread(target=work, daemon=True).start()
        self.after(100, collect)

    def looked_up(self, found):
        self.lookup_btn.configure(state="normal", text="Look up")
        if isinstance(found, Exception):
            messagebox.showwarning("Could not look it up", str(found), parent=self)
            return
        self.kind.set(found.get("kind", "site"))
        self.video.set(bool(found.get("video")))
        for key, var in self.entries.items():
            var.set(found.get(key, ""))
        self.url.set(found.get("url", self.url.get()))
        self.sync()

    def build(self):
        entry = {key: var.get().strip() for key, var in self.entries.items()}
        entry["url"] = self.url.get().strip()
        entry["kind"] = self.kind.get()
        entry["video"] = self.video.get()
        if not entry["url"] or not entry["title"]:
            messagebox.showwarning(
                "Not enough to build with",
                "An address and a title are the least it needs.")
            return
        CopyWindow(self, "Card",
                   core.article_card(entry, first_on_page=self.first_on_page.get()))


class OlderArticles(tk.Toplevel):
    """
    Metadata for an article already on the site. From its link comes all that
    can be worked out; the editor corrects or adds the rest, and the tags and
    the code to paste are made as they type.
    """

    def __init__(self, parent, url, say):
        super().__init__(parent)
        self.say, self.entries, self.entry = say, [], None
        self.title("Metadata for an older article")
        self.list_url = url
        self.minsize(900, 740)
        self.transient(parent)
        tk.Label(self, text="Metadata for an older article", anchor="w",
                 font=("Helvetica", 13, "bold")).pack(fill="x", padx=18, pady=(16, 2))
        tk.Label(self, anchor="w", justify="left", fg="#666", wraplength=850, text=(
            "Paste the article's link. Its title, author, date, series and Scripture "
            "are read from the page; correct them or add what is missing. Then paste "
            "the tags into the post's settings in Squarespace, and the code at the "
            "very end of the article's Code Block, where readers never see it. "
            "Nothing on the site is changed from here.")).pack(fill="x", padx=18, pady=(0, 8))
        top = tk.Frame(self)
        top.pack(fill="x", padx=18)
        self.url = tk.StringVar()
        tk.Label(top, text="Article link").pack(side="left", padx=(0, 8))
        entry = tk.Entry(top, textvariable=self.url, width=48)
        entry.pack(side="left")
        entry.bind("<Return>", lambda _e: self.read(self.url.get()))
        entry.focus_set()
        self.read_btn = tk.Button(top, text="Get its details",
                                  command=lambda: self.read(self.url.get()))
        self.read_btn.pack(side="left", padx=8)
        self.list_btn = tk.Button(top, text="List them all",
                                  command=lambda: self.read(self.list_url))
        self.list_btn.pack(side="left", padx=(0, 8))
        self.note = tk.Label(top, fg="#555", anchor="w")
        self.note.pack(side="left", fill="x", expand=True)

        foot = tk.Frame(self)
        foot.pack(side="bottom", fill="x", padx=18, pady=14)
        self.tags_btn = tk.Button(foot, text="Copy the tags", width=16,
                                  command=lambda: self.copy(0))
        self.tags_btn.pack(side="left")
        self.block_btn = tk.Button(foot, text="Copy the code", width=16,
                                   command=lambda: self.copy(1))
        self.block_btn.pack(side="left", padx=8)
        self.open_btn = tk.Button(foot, text="Open the article", width=16,
                                  command=self.open_page)
        self.open_btn.pack(side="left")
        tk.Button(foot, text="Close", width=9, command=self.destroy).pack(side="right")

        form = tk.Frame(self)
        form.pack(side="bottom", fill="x", padx=18, pady=(8, 0))
        self.vars = {}
        self.known = core.options()["tags"]
        for row, (key, label, hint) in enumerate((
                ("author", "Author", "commas between several"),
                ("series", "Series", "the same words for every part"),
                ("part", "Part", ""),
                ("topics", "Topics", "commas between several"),
                ("scripture", "About a passage", "only if it is, such as Acts 1:8"))):
            self.vars[key] = tk.StringVar()
            self.vars[key].trace_add("write", self.update_tags)
            tk.Label(form, text=label, width=16, anchor="w").grid(row=row, column=0)
            if key == "series":
                self.series_box = ttk.Combobox(form, textvariable=self.vars[key],
                                               width=50)
                self.series_box.grid(row=row, column=1, pady=2)
            else:
                tk.Entry(form, textvariable=self.vars[key], width=52).grid(
                    row=row, column=1, pady=2)
            if key == "topics":
                self.add_topic = ttk.Combobox(form, state="readonly", width=30)
                self.add_topic.grid(row=row, column=2, padx=8, sticky="w")
                self.add_topic.bind("<<ComboboxSelected>>", self.topic_chosen)
                continue
            tk.Label(form, text=hint, fg="#777").grid(row=row, column=2, padx=8,
                                                      sticky="w")
        self.video = tk.BooleanVar()
        self.video.trace_add("write", self.update_tags)
        tk.Checkbutton(form, text="This is a video", variable=self.video).grid(
            row=5, column=1, sticky="w")
        self.offer_tags()
        self.result = tk.Label(form, anchor="w", justify="left", wraplength=850)
        self.result.grid(row=6, column=0, columnspan=3, sticky="w", pady=(6, 4))
        self.code = scrolledtext.ScrolledText(form, height=8, wrap="word", width=100,
                                              font="TkFixedFont", state="disabled")
        self.code.grid(row=7, column=0, columnspan=3, sticky="ew")

        table = tk.Frame(self)
        table.pack(fill="both", expand=True, padx=18, pady=(8, 0))
        columns = (("title", "Article", 370), ("author", "Author", 150),
                   ("tags", "Tags it has", 170), ("scripture", "Scripture", 70),
                   ("stored", "Has the code", 90))
        self.tree = ttk.Treeview(table, columns=[c[0] for c in columns],
                                 show="headings", height=6, selectmode="browse")
        for key, heading, width in columns:
            self.tree.heading(key, text=heading, anchor="w")
            self.tree.column(key, width=width, anchor="w")
        bar = tk.Scrollbar(table, command=self.tree.yview)
        self.tree.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self.selected)
        self.enable(False)
        self.geometry(f"+{parent.winfo_rootx() + 20}+{parent.winfo_rooty() + 10}")

    def offer_tags(self):
        """Known tags to pick from, so there is less to type."""
        self.series_box.configure(values=core.tag_choices(self.known, "series"))
        self.add_topic.configure(values=core.tag_choices(self.known, "topic"))
        self.add_topic.set("add a topic you have used")

    def topic_chosen(self, _event=None):
        picked, now = self.add_topic.get(), core.split_names(self.vars["topics"].get())
        if picked not in now:
            self.vars["topics"].set(", ".join(now + [picked]))
        self.add_topic.set("add a topic you have used")

    def enable(self, on):
        for button in (self.tags_btn, self.block_btn, self.open_btn):
            button.configure(state="normal" if on else "disabled")

    def read(self, url):
        """Fetched on a thread; only the window's own loop touches the window."""
        answer = []
        # Whatever was showing is not what was asked for, so it cannot be copied.
        self.show([])
        self.read_btn.configure(state="disabled")
        self.list_btn.configure(state="disabled")
        self.note.configure(text="Reading…")

        def work():
            try:
                answer.append((core.site_articles(url), None))
            except Exception as exc:                          # noqa: BLE001
                answer.append((None, str(exc)))

        def collect():
            if not self.winfo_exists():
                return
            if not answer:
                self.after(100, collect)
                return
            self.read_btn.configure(state="normal")
            self.list_btn.configure(state="normal")
            result, wrong = answer[0]
            if wrong:
                self.note.configure(text="")
                messagebox.showwarning("Could not read the site", wrong, parent=self)
                return
            self.show(*result)

        threading.Thread(target=work, daemon=True).start()
        self.after(100, collect)

    def show(self, entries, position=None):
        self.entries, self.entry = entries, None
        # What the site already uses is the wording to keep to.
        used = [name for e in entries for name in e["tags"] + e["topics"]]
        if used:
            core.remember_tags(used, topics=[t for e in entries for t in e["topics"]])
            self.known = core.options()["tags"]
            self.offer_tags()
        self.enable(False)
        self.tree.delete(*self.tree.get_children())
        for index, e in enumerate(entries):
            self.tree.insert("", "end", iid=str(index), values=(
                e["title"], ", ".join(e["authors"]), ", ".join(e["tags"]) or "none",
                len(e["scripture"]) or "", "yes" if e["stored"] else ""))
        bare = sum(not e["tags"] for e in entries if e["takes_tags"])
        self.note.configure(text=(f"{len(entries)} listed"
                                  + (f", {bare} without tags" if bare else ""))
                            if entries else "")
        self.result.configure(text="")
        self.code.configure(state="normal")
        self.code.delete("1.0", "end")
        self.code.configure(state="disabled")
        if entries:
            chosen = str(position or 0)
            self.tree.selection_set(chosen)
            self.tree.see(chosen)

    def selected(self, _event=None):
        chosen = self.tree.selection()
        if not chosen:
            return
        self.entry = None                 # so filling the form does not recount
        e = self.entries[int(chosen[0])]
        self.url.set(e["url"])
        self.vars["author"].set(", ".join(e["authors"]))
        self.vars["series"].set(e["series"])
        self.vars["part"].set(e["part"])
        self.vars["topics"].set(", ".join(e["topics"]))
        self.vars["scripture"].set("; ".join(e["main"]))
        self.video.set(e["type"] == "video")
        self.entry = e
        self.enable(True)
        self.update_tags()

    def made(self):
        fields = {key: var.get().strip() for key, var in self.vars.items()}
        fields["type"] = "video" if self.video.get() else "article"
        return core.describe_older(self.entry, fields, self.known)

    def update_tags(self, *_args):
        if self.entry is None:
            return
        tags, block, about = self.made()
        takes = self.entry["takes_tags"]
        self.result.configure(text="Tags:  " + (", ".join(tags) or "none yet")
                              if takes else "Tags:  Squarespace has none for this "
                              "kind of page, so only the code applies.")
        if about["notes"]:
            self.result.configure(
                text=self.result["text"] + "\n" + "\n".join(about["notes"]))
        self.tags_btn.configure(state="normal" if takes and tags else "disabled")
        self.code.configure(state="normal")
        self.code.delete("1.0", "end")
        self.code.insert("1.0", block)
        self.code.configure(state="disabled")

    def copy(self, which):
        made = self.made()
        text = ", ".join(made[0]) if which == 0 else made[1]
        core.remember_tags(made[2]["new_tags"], made[2]["series"], made[2]["topics"])
        self.known = core.options()["tags"]
        self.offer_tags()
        self.clipboard_clear()
        self.clipboard_append(text)
        self.note.configure(text="Tags copied." if which == 0 else
                            "Copied. Replace the one already there."
                            if self.entry["stored"] else
                            "Copied. Paste at the end of the Code Block.")

    def open_page(self):
        import webbrowser
        webbrowser.open(self.entry["url"])


class PdfPrompt(tk.Toplevel):
    """
    Which PDF belongs with this article, if any.

    Squarespace serves an uploaded file from /s/, so only the name is
    needed. Choosing the file fills it in exactly; nothing is read from the
    file itself, so it works just as well typed by someone who does not
    have it to hand.
    """

    def __init__(self, parent, article, suggestion):
        super().__init__(parent)
        self.result = None
        self.title("A PDF for this article?")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        tk.Label(self, text=pathlib.Path(article).name,
                 font=("Helvetica", 11, "bold"), anchor="w", wraplength=460,
                 justify="left").pack(fill="x", padx=18, pady=(16, 2))
        tk.Label(self, anchor="w", justify="left", fg="#666", wraplength=460,
                 text=("The article will link to this at /s/ plus the name. "
                       "Whoever uploads it must use exactly the same name.")
                 ).pack(fill="x", padx=18, pady=(0, 10))

        row = tk.Frame(self)
        row.pack(fill="x", padx=18)
        self.name = tk.StringVar(value=suggestion)
        tk.Entry(row, textvariable=self.name, width=46).pack(side="left")
        tk.Button(row, text="Choose the PDF\u2026",
                  command=self.browse).pack(side="left", padx=8)

        foot = tk.Frame(self)
        foot.pack(fill="x", padx=18, pady=16)
        tk.Button(foot, text="No PDF", width=10,
                  command=lambda: self.done(None)).pack(side="left")
        tk.Button(foot, text="Use this name", width=14,
                  command=self.accept).pack(side="right")
        self.protocol("WM_DELETE_WINDOW", lambda: self.done(None))
        self.geometry(f"+{parent.winfo_rootx() + 50}+{parent.winfo_rooty() + 70}")
        self.wait_window(self)

    def browse(self):
        chosen = filedialog.askopenfilename(
            title="Choose the PDF", filetypes=[("PDF", "*.pdf")])
        if chosen:
            self.name.set(pathlib.Path(chosen).name)

    def accept(self):
        self.done(self.name.get().strip() or None)

    def done(self, value):
        self.result = value
        self.destroy()


class DetailsPrompt(tk.Toplevel):
    """
    The series, part and topics of the article being converted. An InDesign
    export has nowhere handy to type them, and choosing from the tags already
    in use keeps their wording the same. Anything the article does state is
    filled in to begin with. result is None if it is to be left as it was.
    """

    def __init__(self, parent, article, title, found):
        super().__init__(parent)
        self.result = None
        self.known = core.options()["tags"]
        self.title("About this article")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        tk.Label(self, text=title or pathlib.Path(article).name, anchor="w",
                 font=("Helvetica", 12, "bold"), wraplength=620,
                 justify="left").pack(fill="x", padx=18, pady=(16, 2))
        tk.Label(self, anchor="w", justify="left", fg="#666", wraplength=620, text=(
            "Stored in the code, where readers never see it, and used for the tags. "
            "Choose from the lists where you can: other articles are matched to this "
            "one by the exact wording.")).pack(fill="x", padx=18, pady=(0, 10))

        series, part = core.suggest_series(title, self.known)
        start = {"series": found.get("series") or series,
                 "part": found.get("part") or part,
                 "topics": ", ".join(core.split_names(
                     (found.get("topics") or "").replace(";", ","))),
                 "scripture": found.get("scripture") or ""}
        form = tk.Frame(self)
        form.pack(fill="x", padx=18)
        self.vars = {}
        for row, (key, label, hint) in enumerate((
                ("series", "Series", "blank if it is not in one"),
                ("part", "Part", "its number in the series"),
                ("topics", "Topics", ""),
                ("scripture", "About a passage", "only if it is, such as Acts 1:8"))):
            self.vars[key] = tk.StringVar(value=start[key])
            tk.Label(form, text=label, width=15, anchor="w").grid(row=row, column=0)
            if key == "series":
                ttk.Combobox(form, textvariable=self.vars[key], width=42,
                             values=core.tag_choices(self.known, "series")).grid(
                                 row=row, column=1, pady=3)
            else:
                tk.Entry(form, textvariable=self.vars[key], width=44).grid(
                    row=row, column=1, pady=3)
            if key == "topics":
                self.add_topic = ttk.Combobox(
                    form, state="readonly", width=26,
                    values=core.tag_choices(self.known, "topic"))
                self.add_topic.set("add a topic")
                self.add_topic.grid(row=row, column=2, padx=8, sticky="w")
                self.add_topic.bind("<<ComboboxSelected>>", self.topic_chosen)
            else:
                tk.Label(form, text=hint, fg="#777").grid(row=row, column=2, padx=8,
                                                          sticky="w")
        self.note = tk.Label(self, anchor="w", justify="left", wraplength=620)
        self.note.pack(fill="x", padx=18, pady=(8, 0))
        for key in ("series", "topics"):
            self.vars[key].trace_add("write", self.check)
        self.check()

        foot = tk.Frame(self)
        foot.pack(fill="x", padx=18, pady=16)
        tk.Button(foot, text="Skip", width=10, command=self.destroy).pack(side="left")
        tk.Button(foot, text="Add to the article", width=18,
                  command=self.accept).pack(side="right")
        self.geometry(f"+{parent.winfo_rootx() + 40}+{parent.winfo_rooty() + 60}")
        self.wait_window(self)

    def topic_chosen(self, _event=None):
        picked, now = self.add_topic.get(), core.split_names(self.vars["topics"].get())
        if picked not in now:
            self.vars["topics"].set(", ".join(now + [picked]))
        self.add_topic.set("add a topic")

    def check(self, *_args):
        """Say, while it can still be changed, what a new wording would do."""
        lines = [] if self.known else [
            "Your list of tags is empty. Fill it from the site under "
            "Preferences \u203a Tags."]
        names = [self.vars["series"].get(), *core.split_names(self.vars["topics"].get())]
        for name in filter(None, (n.strip() for n in names)):
            wording, near = core.settle_tag(name, self.known)
            if near:
                lines.append(f"\u201c{name}\u201d is close to \u201c{near}\u201d, which is "
                             "in your list. Is it the same?")
            elif wording != name:
                lines.append(f"\u201c{name}\u201d will be written \u201c{wording}\u201d.")
            elif self.known and wording not in [t["name"] for t in self.known]:
                lines.append(f"\u201c{name}\u201d is new, and will join your list.")
        self.note.configure(text="\n".join(lines))

    def accept(self):
        self.result = {key: var.get().strip() for key, var in self.vars.items()}
        self.destroy()


class StylePicker(tk.Toplevel):
    """
    Which of the template's styles to copy into an author's document.

    Grouped so the useful ones come first: the names the converter knows,
    then the house list, then everything else. Word's generated "X Char"
    styles are left out, since they travel with their paragraph style.
    """

    GROUPS = [
        ("recognised", "The converter understands these",
         "Applied in Word, these become the blurb, pull quotes, verse and "
         "the rest."),
        ("preferred", "House styles",
         "No special meaning, but part of how an article should look."),
        ("custom", "Other styles in this template", ""),
        ("character", "Character styles",
         "Applied to words within a paragraph rather than to the whole of it."),
        ("builtin", "Word's own styles", ""),
    ]

    def __init__(self, parent, template, rows, chosen, on_save):
        super().__init__(parent)
        self.on_save = on_save
        self.template = template
        self.title("Styles in this template")
        self.minsize(520, 600)
        self.transient(parent)
        self.grab_set()
        self.vars = {}

        tk.Label(self, text=pathlib.Path(template).name,
                 font=("Helvetica", 12, "bold"), anchor="w").pack(
                 fill="x", padx=18, pady=(16, 2))
        tk.Label(self, anchor="w", justify="left", fg="#666", wraplength=470,
                 text=("Tick the styles to copy into an author's document. "
                       "This is asked once per template; reopen it from "
                       "Preferences.")).pack(fill="x", padx=18, pady=(0, 8))

        canvas = tk.Canvas(self, highlightthickness=0, height=400)
        bar = tk.Scrollbar(self, orient="vertical", command=canvas.yview)
        inner = tk.Frame(canvas)
        inner.bind("<Configure>",
                   lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=bar.set)
        canvas.pack(side="left", fill="both", expand=True, padx=(18, 0), pady=4)
        bar.pack(side="right", fill="y", pady=4)

        for key, heading, note in self.GROUPS:
            group = [r for r in rows if r["group"] == key]
            if not group:
                continue
            tk.Label(inner, text=heading, font=("Helvetica", 10, "bold"),
                     anchor="w").pack(fill="x", pady=(12, 0))
            if note:
                tk.Label(inner, text=note, anchor="w", justify="left",
                         fg="#777", wraplength=430).pack(fill="x")
            for row in group:
                var = tk.BooleanVar(value=row["name"] in chosen)
                label = row["name"]
                if row["role"]:
                    label += f"   \u2192 {row['role']}"
                tk.Checkbutton(inner, text=label, variable=var, anchor="w"
                               ).pack(fill="x")
                self.vars[row["name"]] = var

        foot = tk.Frame(self)
        foot.pack(fill="x", padx=18, pady=14)
        tk.Button(foot, text="Tick the recognised ones", width=22,
                  command=lambda: self.preset(rows)).pack(side="left")
        tk.Button(foot, text="Cancel", width=9, command=self.destroy).pack(side="right")
        tk.Button(foot, text="Save", width=9, command=self.save).pack(side="right", padx=8)
        self.geometry(f"+{parent.winfo_rootx() + 30}+{parent.winfo_rooty() + 30}")

    def preset(self, rows):
        for row in rows:
            var = self.vars.get(row["name"])
            if var is not None:
                var.set(row["group"] in ("recognised", "preferred"))

    def save(self):
        names = [n for n, v in self.vars.items() if v.get()]
        core.remember_style_choice(self.template, names)
        self.destroy()
        self.on_save(names)


class DroppedFiles(tk.Toplevel):
    """
    Shown when an article is dropped onto the application. Converting
    straight away is convenient, but the settings may have moved since last
    time, so they are spelled out before anything happens.
    """

    def __init__(self, parent, names, settings_lines):
        super().__init__(parent)
        self.result = None
        self.title("Convert now?")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        heading = names[0] if len(names) == 1 else f"{len(names)} files"
        tk.Label(self, text=heading, font=("Helvetica", 12, "bold"),
                 anchor="w", wraplength=420, justify="left").pack(
                 fill="x", padx=18, pady=(18, 2))
        if len(names) > 1:
            tk.Label(self, text="\n".join(names[:6]) +
                     ("\n…" if len(names) > 6 else ""),
                     anchor="w", justify="left", fg="#666").pack(fill="x", padx=18)

        tk.Label(self, text="Settings in use", anchor="w", fg="#444",
                 font=("Helvetica", 10, "bold")).pack(fill="x", padx=18, pady=(14, 2))
        if settings_lines:
            body = "\n".join("\u2022  " + line for line in settings_lines)
        else:
            body = "\u2022  everything at its default"
        tk.Label(self, text=body, anchor="w", justify="left", fg="#666",
                 wraplength=420).pack(fill="x", padx=18)

        row = tk.Frame(self)
        row.pack(fill="x", padx=18, pady=18)
        tk.Button(row, text="Convert now", width=14,
                  command=lambda: self.done("convert")).pack(side="left")
        tk.Button(row, text="Open, don\u2019t convert yet", width=22,
                  command=lambda: self.done("open")).pack(side="left", padx=8)
        tk.Button(row, text="Cancel", width=9,
                  command=lambda: self.done(None)).pack(side="right")

        self.protocol("WM_DELETE_WINDOW", lambda: self.done(None))
        self.update_idletasks()
        self.geometry(f"+{parent.winfo_rootx() + 40}+{parent.winfo_rooty() + 60}")
        self.wait_window(self)

    def done(self, value):
        self.result = value
        self.destroy()


class Preferences(tk.Toplevel):
    """What goes into an article, in what order, and how it is written."""

    def __init__(self, parent, opts, on_save):
        super().__init__(parent)
        self.opts = opts
        self.on_save = on_save
        self.title("Preferences")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        pad = {"padx": 18}

        # --- the blocks, in order ---
        tk.Label(self, text="What goes into an article", anchor="w",
                 font=("Helvetica", 12, "bold")).pack(fill="x", pady=(18, 2), **pad)
        tk.Label(self, anchor="w", justify="left", fg="#666",
                 text=("Tick to include. Select one and move it to change the order.\n"
                       "The article body is always included; footnotes always come last.")
                 ).pack(fill="x", **pad)

        body = tk.Frame(self)
        body.pack(fill="x", pady=(8, 0), **pad)
        self.listbox = tk.Listbox(body, height=10, exportselection=False,
                                  activestyle="none", width=34)
        self.listbox.pack(side="left")
        buttons = tk.Frame(body)
        buttons.pack(side="left", padx=10)
        tk.Button(buttons, text="Move up", width=11,
                  command=lambda: self.move(-1)).pack(pady=2)
        tk.Button(buttons, text="Move down", width=11,
                  command=lambda: self.move(1)).pack(pady=2)
        tk.Button(buttons, text="Include / omit", width=13,
                  command=self.toggle).pack(pady=(12, 2))

        self.labels = core.block_labels(opts["style_rules"])
        self.order = list(opts["order"])
        self.include = dict(opts["include"])
        self.refresh()

        tk.Label(self, anchor="w", justify="left", fg="#666", wraplength=430,
                 text=("How an article LOOKS \u2014 headings, blurb, pull quotes and "
                       "the rest \u2014 is set under Designer \u203a Article styles.")
                 ).pack(fill="x", pady=(16, 0), **pad)

        # --- reading time ---
        tk.Label(self, text="Reading time", anchor="w",
                 font=("Helvetica", 12, "bold")).pack(fill="x", pady=(18, 2), **pad)
        wpm_row = tk.Frame(self)
        wpm_row.pack(fill="x", **pad)
        self.wpm = tk.StringVar(value=str(opts["words_per_minute"]))
        tk.Spinbox(wpm_row, from_=80, to=400, increment=10, width=6,
                   textvariable=self.wpm).pack(side="left")
        tk.Label(wpm_row, fg="#666",
                 text="  words a minute. Lower for a heavier read.").pack(side="left")

        # --- where files go ---
        tk.Label(self, text="Where finished files go", anchor="w",
                 font=("Helvetica", 12, "bold")).pack(fill="x", pady=(18, 2), **pad)
        self.output = tk.StringVar(value=opts["output"])
        tk.Radiobutton(self, text="Beside the original", value="beside",
                       variable=self.output, anchor="w", command=self.sync
                       ).pack(fill="x", **pad)
        folder_row = tk.Frame(self)
        folder_row.pack(fill="x", **pad)
        tk.Radiobutton(folder_row, text="This folder:", value="folder",
                       variable=self.output, command=self.sync).pack(side="left")
        self.folder = tk.StringVar(value=opts["output_folder"])
        self.folder_label = tk.Label(folder_row, textvariable=self.folder, fg="#666",
                                     anchor="w", wraplength=240)
        self.folder_label.pack(side="left", fill="x", expand=True)
        tk.Button(folder_row, text="Choose…", command=self.pick_folder).pack(side="right")

        # --- buttons ---
        foot = tk.Frame(self)
        foot.pack(fill="x", pady=18, **pad)
        tk.Button(foot, text="Reset to defaults", width=16,
                  command=self.reset).pack(side="left")
        tk.Button(foot, text="Cancel", width=10, command=self.destroy).pack(side="right")
        tk.Button(foot, text="Save", width=10,
                  command=self.save).pack(side="right", padx=8)

        self.sync()
        self.update_idletasks()
        self.geometry(f"+{parent.winfo_rootx() + 30}+{parent.winfo_rooty() + 30}")

    # -- the block list --
    def refresh(self, select=None):
        self.listbox.delete(0, "end")
        for name in self.order:
            mark = "x" if self.include.get(name) else " "
            label = self.labels[name]
            if name == core.FIXED_BLOCK:
                label += "   (always included)"
            self.listbox.insert("end", f" [{mark}]  {label}")
        self.listbox.insert("end", "       Footnotes   (always last)")
        self.listbox.itemconfigure(len(self.order), foreground="#999")
        if select is not None:
            self.listbox.selection_set(select)
            self.listbox.activate(select)

    def selected(self):
        choice = self.listbox.curselection()
        if not choice or choice[0] >= len(self.order):
            return None
        return choice[0]

    def move(self, step):
        index = self.selected()
        if index is None:
            return
        target = index + step
        if not 0 <= target < len(self.order):
            return
        self.order[index], self.order[target] = self.order[target], self.order[index]
        self.refresh(select=target)

    def toggle(self):
        index = self.selected()
        if index is None:
            return
        name = self.order[index]
        if name == core.FIXED_BLOCK:
            messagebox.showinfo("Always included",
                                "The article body cannot be left out, though it "
                                "can be moved.")
            return
        self.include[name] = not self.include.get(name)
        self.refresh(select=index)

    # -- the rest --
    def pick_folder(self):
        chosen = filedialog.askdirectory(title="Where should finished files go?")
        if chosen:
            self.folder.set(chosen)
            self.output.set("folder")
            self.sync()

    def sync(self):
        """Keep the dialog honest about what depends on what."""
        state = "normal" if self.output.get() == "folder" else "disabled"
        self.folder_label.configure(fg="#333" if state == "normal" else "#999")

    def reset(self):
        if not messagebox.askyesno(
                "Reset to defaults",
                "Put every setting back to the way it comes out of the box?"):
            return
        # Blocks of the editor's own go back to their starting place.
        fresh = core.options({"style_rules": self.opts["style_rules"]})
        self.order, self.include = fresh["order"], fresh["include"]
        self.wpm.set(str(core.DEFAULTS["words_per_minute"]))
        self.output.set(core.DEFAULTS["output"])
        self.folder.set(core.DEFAULTS["output_folder"])
        self.refresh()
        self.sync()

    def save(self):
        try:
            words = int(self.wpm.get())
        except ValueError:
            words = core.DEFAULTS["words_per_minute"]
        data = core.load_settings()
        data.update({
            "order": self.order,
            "include": self.include,
            "words_per_minute": max(80, min(400, words)),
            "output": self.output.get(),
            "output_folder": self.folder.get(),
        })
        core.save_settings(data)
        self.destroy()
        self.on_save()


class ColorChoice:
    """
    A link colour: the text's, the site's link colour, the byline's, or one
    typed or picked. get() and set() speak the stored value ("text", "link",
    "byline" or "#rrggbb"), so the panel treats it like any other variable.
    """

    def __init__(self, parent, value, with_byline):
        from tkinter import colorchooser
        self.colorchooser = colorchooser
        self.mode = tk.StringVar()
        self.hex = tk.StringVar()
        choices = [("text", "Text colour"), ("link", "Site’s link colour")]
        if with_byline:
            choices.append(("byline", "Same as byline"))
        line = tk.Frame(parent)
        line.pack(fill="x")
        for val, text in choices:
            tk.Radiobutton(line, text=text, value=val, variable=self.mode,
                           command=self.sync).pack(side="left")
        custom = tk.Frame(parent)
        custom.pack(fill="x")
        tk.Radiobutton(custom, text="This colour:", value="custom", variable=self.mode,
                       command=self.sync).pack(side="left")
        self.entry = tk.Entry(custom, textvariable=self.hex, width=9)
        self.entry.pack(side="left")
        self.button = tk.Button(custom, text="Choose…", command=self.choose)
        self.button.pack(side="left", padx=6)
        self.set(value)

    def sync(self):
        state = "normal" if self.mode.get() == "custom" else "disabled"
        self.entry.configure(state=state)

    def choose(self):
        _rgb, chosen = self.colorchooser.askcolor(
            color=self.hex.get() if core.HEX_COLOR.match(self.hex.get()) else None)
        if chosen:
            self.hex.set(chosen.upper())
            self.mode.set("custom")
            self.sync()

    def get(self):
        if self.mode.get() != "custom":
            return self.mode.get()
        value = self.hex.get().strip()
        return value if value.startswith("#") else "#" + value

    def set(self, value):
        value = str(value)
        if core.HEX_COLOR.match(value):
            self.mode.set("custom")
            self.hex.set(value)
        else:
            self.mode.set(value if value in ("text", "link", "byline") else "text")
        self.sync()


class RowEditor(tk.Toplevel):
    """
    A table with a form beneath it for whichever row is selected. The two
    windows built on it differ only in their columns, fields and checks.
    """
    title_text = intro = add_label = ""
    columns = ()          # (key, heading, width)
    movable = False

    def __init__(self, parent, rows, on_save):
        super().__init__(parent)
        self.rows = copy.deepcopy(rows)          # so that Cancel changes nothing
        self.on_save, self.current = on_save, None
        self.title(self.title_text)
        self.minsize(760, 620)
        self.transient(parent)
        self.grab_set()
        tk.Label(self, text=self.title_text, font=("Helvetica", 13, "bold"),
                 anchor="w").pack(fill="x", padx=18, pady=(16, 2))
        tk.Label(self, text=self.intro, anchor="w", justify="left", fg="#666",
                 wraplength=710).pack(fill="x", padx=18, pady=(0, 8))

        foot = tk.Frame(self)
        foot.pack(side="bottom", fill="x", padx=18, pady=14)
        tk.Button(foot, text="Reset to defaults", width=16,
                  command=self.reset).pack(side="left")
        tk.Button(foot, text="Cancel", width=9, command=self.destroy).pack(side="right")
        tk.Button(foot, text="Save", width=9, command=self.save).pack(side="right", padx=8)

        self.form = tk.Frame(self)
        self.form.pack(side="bottom", fill="x", padx=18, pady=(10, 0))
        self.build_form()

        buttons = tk.Frame(self)
        buttons.pack(side="bottom", fill="x", padx=18, pady=(6, 0))
        tk.Button(buttons, text=self.add_label, command=self.add).pack(side="left")
        self.remove_btn = tk.Button(buttons, text="Remove", command=self.remove)
        self.remove_btn.pack(side="left", padx=8)
        if self.movable:
            tk.Button(buttons, text="Move up",
                      command=lambda: self.move(-1)).pack(side="left")
            tk.Button(buttons, text="Move down",
                      command=lambda: self.move(1)).pack(side="left", padx=8)

        table = tk.Frame(self)
        table.pack(fill="both", expand=True, padx=18)
        self.tree = ttk.Treeview(table, columns=[c[0] for c in self.columns],
                                 show="headings", height=11, selectmode="browse")
        for key, heading, width in self.columns:
            self.tree.heading(key, text=heading, anchor="w")
            self.tree.column(key, width=width, anchor="w")
        bar = tk.Scrollbar(table, command=self.tree.yview)
        self.tree.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self.selected)
        self.refresh(self.rows[0]["id"] if self.rows else None)
        self.geometry(f"+{parent.winfo_rootx() + 30}+{parent.winfo_rooty() + 20}")

    # -- the form --
    def field(self, label, var, note="", width=44):
        row = tk.Frame(self.form)
        row.pack(fill="x", pady=2)
        tk.Label(row, text=label, width=20, anchor="w").pack(side="left")
        entry = tk.Entry(row, textvariable=var, width=width)
        entry.pack(side="left")
        if note:
            tk.Label(row, text=note, fg="#777").pack(side="left", padx=8)
        return entry

    def tick(self, text, var):
        box = tk.Checkbutton(self.form, text=text, variable=var, anchor="w")
        box.pack(fill="x")
        return box

    # -- the table --
    def refresh(self, select):
        self.current = None
        self.tree.delete(*self.tree.get_children())
        for row in self.rows:
            self.tree.insert("", "end", iid=row["id"], values=self.describe(row))
        if select is None:                # an empty list has nothing to show
            self.load(self.blank(""))
            self.remove_btn.configure(state="disabled")
            return
        self.tree.selection_set(select)
        self.tree.see(select)
        self.show(select)

    def row(self, id_):
        return next(r for r in self.rows if r["id"] == id_)

    def show(self, id_):
        self.current = id_
        self.load(self.row(id_))
        self.remove_btn.configure(
            state="disabled" if id_ in self.built_in else "normal")

    def commit(self):
        """What is in the form goes into its row."""
        if self.current:
            row = self.row(self.current)
            self.store(row)
            self.tree.item(self.current, values=self.describe(row))

    def selected(self, _event=None):
        chosen = self.tree.selection()
        if chosen and chosen[0] != self.current:
            self.commit()
            self.show(chosen[0])

    def add(self):
        self.commit()
        row = self.blank("own-" + uuid.uuid4().hex[:8])
        self.rows.append(row)
        self.refresh(row["id"])
        self.first.focus_set()

    def remove(self):
        if self.current is None or self.current in self.built_in:
            return
        index = self.rows.index(self.row(self.current))
        del self.rows[index]
        self.refresh(self.rows[max(0, index - 1)]["id"] if self.rows else None)

    def move(self, step):
        self.commit()
        index = self.rows.index(self.row(self.current))
        target = index + step
        if 0 <= target < len(self.rows):
            self.rows[index], self.rows[target] = self.rows[target], self.rows[index]
            self.refresh(self.current)

    def reset(self):
        if messagebox.askyesno(
                "Reset to defaults",
                "Put this list back to the way it comes out of the box? "
                "Anything you added to it is removed.", parent=self):
            self.rows = self.defaults()
            self.refresh(self.rows[0]["id"] if self.rows else None)

    def save(self):
        self.commit()
        wrong = self.problem()
        if wrong:
            id_, text = wrong
            self.refresh(id_)
            messagebox.showwarning("Not quite", text, parent=self)
            return
        data = core.load_settings()
        self.write(data)
        core.save_settings(data)
        self.destroy()
        self.on_save()


class StyleRules(RowEditor):
    """Which Word and InDesign styles are recognised, and what they become."""
    title_text = "Styles and what they become"
    intro = ("Each line is a style the converter looks for in an article. Change "
             "what it answers to, what happens to it, and whether you are warned "
             "when an article has none, or add styles of your own. An exact name "
             "always wins, so a line for \u201cHeading 2\u201d replaces what that "
             "style normally does.")
    add_label = "Add a style"
    columns = (("names", "Style", 210), ("becomes", "Becomes", 390),
               ("expected", "Warn if missing", 120))
    built_in = core.BUILTIN_RULES
    LABELS = dict(core.ACTIONS)

    def build_form(self):
        self.names, self.action = tk.StringVar(), tk.StringVar()
        self.css = tk.StringVar()
        self.similar, self.expected = tk.BooleanVar(), tk.BooleanVar()
        self.first = self.field("Style names", self.names, "commas between several")
        row = tk.Frame(self.form)
        row.pack(fill="x", pady=2)
        tk.Label(row, text="Becomes", width=20, anchor="w").pack(side="left")
        box = ttk.Combobox(row, textvariable=self.action, state="readonly", width=42,
                           values=list(self.LABELS.values()))
        box.pack(side="left")
        box.bind("<<ComboboxSelected>>", self.sync)
        self.css_entry = self.field("CSS class", self.css,
                                    "blank: made from the name")
        self.tick("Also match longer names containing one of these "
                  "(\u201cVerse\u201d matches \u201cVerse Block\u201d)", self.similar)
        self.tick("Warn when an article has none", self.expected)

    def sync(self, _event=None):
        own = self.chosen_action() in core.OWN_CLASS_ACTIONS
        self.css_entry.configure(state="normal" if own else "disabled")

    def chosen_action(self):
        return next(k for k, v in self.LABELS.items() if v == self.action.get())

    def describe(self, row):
        becomes = self.LABELS[row["action"]]
        if row["action"] in core.OWN_CLASS_ACTIONS:
            becomes += f"  ({row['css_class'] or 'class not set'})"
        return (", ".join(row["names"]) or "(no name yet)", becomes,
                "yes" if row["expected"] else "")

    def load(self, row):
        self.names.set(", ".join(row["names"]))
        self.action.set(self.LABELS[row["action"]])
        self.css.set(row["css_class"])
        self.similar.set(row["similar"])
        self.expected.set(row["expected"])
        self.sync()

    def store(self, row):
        names, action = core.split_names(self.names.get()), self.chosen_action()
        css = ""
        if action in core.OWN_CLASS_ACTIONS:
            css = self.css.get().strip()
            css = core.css_class(css or (names or ["own"])[0], row["id"]) \
                if css or names else ""
        row.update(names=names, action=action, css_class=css,
                   similar=self.similar.get(), expected=self.expected.get())

    def blank(self, id_):
        return {"id": id_, "names": [], "action": "class", "css_class": "",
                "similar": False, "expected": False}

    def defaults(self):
        return core.merged_rules(None)

    def problem(self):
        taken, theirs = {}, {c for c, _ in core.ARTICLE_CLASSES} | {"cbm-article"}
        for row in self.rows:
            if not row["names"] and row["id"] not in self.built_in:
                return row["id"], "Give this style a name, or remove it."
            if row["css_class"] in theirs:
                return row["id"], (f"{row['css_class']} is a class the converter "
                                   "uses itself. Choose another name.")
            for name in row["names"]:
                key = name.lower()
                if key in taken:
                    return row["id"], (f"\u201c{name}\u201d is on two lines, so one "
                                       "would never be used. Take it off one of them.")
                taken[key] = row["id"]
        return None

    def write(self, data):
        data["style_rules"] = core.changed_rules(self.rows)


class TagList(RowEditor):
    """The agreed wording of every tag, and what else should become it."""
    title_text = "Tags"
    intro = ("The wording to use for each series and topic. Squarespace treats "
             "tags that differ by even a capital letter as different, so the "
             "converter writes them all as they are here. Change a tag's wording "
             "and the old one is kept beside it, so articles that still use it "
             "come out with the new.")
    add_label = "Add a tag"
    columns = (("name", "Tag", 280), ("kind", "Offered as", 130),
               ("also", "Also written as", 310))
    kinds = {"both": "series or topic", "series": "series", "topic": "topic",
             "none": "neither"}
    built_in = frozenset()

    def __init__(self, parent, tags, url, on_save):
        self.url = url
        super().__init__(parent, [{"id": uuid.uuid4().hex[:8], "name": t["name"],
                                   "also": list(t.get("also") or []), "was": t["name"],
                                   "kind": t.get("kind", "")}
                                  for t in tags], on_save)

    def build_form(self):
        self.name, self.also = tk.StringVar(), tk.StringVar()
        self.first = self.field("Tag", self.name, "exactly as it should appear")
        self.field("Also written as", self.also, "commas between several")
        self.kind = tk.StringVar()
        line = tk.Frame(self.form)
        line.pack(fill="x", pady=2)
        tk.Label(line, text="Offered as", width=20, anchor="w").pack(side="left")
        ttk.Combobox(line, textvariable=self.kind, state="readonly", width=18,
                     values=list(self.kinds.values())).pack(side="left")
        tk.Label(line, fg="#777", text="  which list it is in when converting; "
                 "an author's name is neither").pack(side="left")
        row = tk.Frame(self.form)
        row.pack(fill="x", pady=(8, 0))
        self.site_btn = tk.Button(row, text="Add the site's tags",
                                  command=self.from_site)
        self.site_btn.pack(side="left")
        tk.Button(row, text="Copy the list", command=self.copy).pack(
            side="left", padx=8)
        self.note = tk.Label(row, fg="#555", anchor="w")
        self.note.pack(side="left", fill="x", expand=True)

    def describe(self, row):
        return (row["name"] or "(no wording yet)", self.kinds[row["kind"] or "both"],
                ", ".join(row["also"]))

    def load(self, row):
        self.name.set(row["name"])
        self.also.set(", ".join(row["also"]))
        self.kind.set(self.kinds[row["kind"] or "both"])

    def store(self, row):
        name = " ".join(self.name.get().replace(",", " ").split())
        also = [n for n in core.split_names(self.also.get()) if n != name]
        was = row["was"]
        if was and was != name and was not in also:
            also.append(was)
        kind = next(k for k, text in self.kinds.items() if text == self.kind.get())
        # Left alone, one not yet known stays so, and is learnt from use.
        if kind != (row["kind"] or "both"):
            row["kind"] = kind
        row.update(name=name, also=also)

    def blank(self, id_):
        return {"id": id_, "name": "", "also": [], "was": "", "kind": ""}

    def defaults(self):
        return []

    def plain(self):
        return [{"name": r["name"], "also": r["also"], "kind": r["kind"]}
                for r in self.rows]

    def copy(self):
        self.commit()
        self.clipboard_clear()
        self.clipboard_append("\n".join(r["name"] for r in self.rows if r["name"]))
        self.note.configure(text="Copied, one to a line.")

    def from_site(self):
        """Fetched on a thread; only the window's own loop touches the window."""
        answer = []
        self.site_btn.configure(state="disabled")
        self.note.configure(text="Reading…")

        def work():
            try:
                answer.append((core.site_tags(self.url), None))
            except Exception as exc:                          # noqa: BLE001
                answer.append((None, str(exc)))

        def collect():
            if not self.winfo_exists():
                return
            if not answer:
                self.after(100, collect)
                return
            self.site_btn.configure(state="normal")
            found, wrong = answer[0]
            if wrong:
                self.note.configure(text="")
                messagebox.showwarning("Could not read the site", wrong, parent=self)
                return
            self.commit()
            have = {r["name"] for r in self.rows}
            tags, categories = found
            new = [t for t in core.add_tags(self.plain(), tags + categories)
                   if t["name"] not in have]
            self.rows += [{**t, "id": uuid.uuid4().hex[:8], "was": t["name"]}
                          for t in new]
            core.mark_tags(self.rows, categories, "topic")
            self.rows.sort(key=lambda r: r["name"].lower())
            self.refresh(self.current or (self.rows[0]["id"] if self.rows else None))
            self.note.configure(text=f"{len(new)} added from the site.")

        threading.Thread(target=work, daemon=True).start()
        self.after(100, collect)

    def problem(self):
        taken = {}
        for row in self.rows:
            if not row["name"]:
                return row["id"], "Give this tag its wording, or remove it."
            for name in [row["name"], *row["also"]]:
                key = core.tag_key(name)
                if taken.get(key, row["id"]) != row["id"]:
                    return row["id"], (f"\u201c{name}\u201d is on two lines, so the "
                                       "converter could not tell which to use. Take "
                                       "it off one of them.")
                taken[key] = row["id"]
        return None

    def write(self, data):
        data["tags"] = sorted(self.plain(), key=lambda t: t["name"].lower())


class HeaderSections(RowEditor):
    """What is printed above the code, for Squarespace's own boxes."""
    title_text = "Above the code"
    intro = ("These are printed at the top of each converted file, above the line "
             "that marks where the code begins, in this order. A section of your own "
             "takes its text from a paragraph in the style you name, or from a line "
             "before the first heading that starts with that name and a colon. The "
             "paragraph is then left out of the article itself.")
    add_label = "Add a section"
    columns = (("heading", "Heading", 230), ("source", "Taken from", 340),
               ("on", "Shown", 70))
    built_in = core.BUILTIN_HEADER
    movable = True
    SOURCES = {"title": "the article's title", "author": "the article's author",
               "tags": "the Type, Series and Topics lines, and Scripture",
               "scripture": "references found in the article",
               "pdf": "the PDF link, when there is one",
               "profiles": "the byline, when a page is needed"}

    def build_form(self):
        self.heading, self.names = tk.StringVar(), tk.StringVar()
        self.text, self.limit = tk.StringVar(), tk.StringVar()
        self.on = tk.BooleanVar()
        self.first = self.field("Heading", self.heading)
        self.names_entry = self.field("From this style", self.names,
                                      "or a \u201cName:\u201d line")
        self.text_entry = self.field("If none, use this", self.text,
                                     "blank: warn instead")
        tk.Label(self.form, fg="#777", anchor="w", text=(
            "You can use  " + "  ".join("{%s}" % n for n in core.HEADER_TOKENS)
            + "  in it. Leave the style blank to always use this text.")
            ).pack(fill="x")
        self.limit_entry = self.field("Warn when over", self.limit,
                                      "characters; 0 for no limit", width=8)
        self.tick("Show this section", self.on)

    def describe(self, row):
        source = self.SOURCES.get(row["id"])
        if source is None:
            source = " / ".join(
                ([", ".join(row["names"])] if row["names"] else [])
                + ([f"\u201c{row['text']}\u201d"] if row["text"] else []))
        return row["heading"], source, "yes" if row["on"] else "no"

    def load(self, row):
        self.heading.set(row["heading"])
        self.names.set(", ".join(row["names"]))
        self.text.set(row["text"])
        self.limit.set(str(row["limit"]))
        self.on.set(row["on"])
        state = "disabled" if row["id"] in core.COMPUTED_HEADER else "normal"
        for entry in (self.names_entry, self.text_entry, self.limit_entry):
            entry.configure(state=state)

    def store(self, row):
        limit = self.limit.get().strip()
        row.update(heading=self.heading.get().strip(),
                   names=core.split_names(self.names.get()),
                   text=self.text.get().strip(),
                   limit=int(limit) if limit.isdecimal() else 0, on=self.on.get())

    def blank(self, id_):
        return {"id": id_, "heading": "NEW SECTION", "names": [], "text": "",
                "limit": 0, "on": True}

    def defaults(self):
        return core.merged_header(None)

    def problem(self):
        for row in self.rows:
            if not row["heading"]:
                return row["id"], "Give this section a heading."
            if row["id"] not in core.COMPUTED_HEADER and row["on"] \
                    and not row["names"] and not row["text"]:
                return row["id"], ("Say where this section's text comes from: a style, "
                                   "some text, or both.")
        return None

    def write(self, data):
        data["header"] = self.rows


class ArticleGroups(RowEditor):
    """Which other articles are shown after each article, and under what."""
    title_text = "Groups after each article"
    intro = ("Every article on the site can end with groups of others, chosen when "
             "the page is opened. They appear in this order, and no article is shown "
             "twice. A group with nothing to show is left out. Saving gives you the "
             "script to paste into Squarespace: a change here reaches the site only "
             "when that is pasted.")
    add_label = "Add a group"
    columns = (("heading", "Heading", 210), ("kind", "Shows", 300),
               ("count", "How many", 80), ("alone", "If no series", 85),
               ("on", "Shown", 60))
    built_in = frozenset()
    movable = True

    def __init__(self, parent, groups, tags, on_save):
        self.known = [t["name"] for t in tags]
        super().__init__(parent, groups, on_save)

    def build_form(self):
        self.heading, self.kind, self.tag = tk.StringVar(), tk.StringVar(), tk.StringVar()
        self.count, self.alone = tk.StringVar(), tk.StringVar()
        self.on = tk.BooleanVar()
        self.first = self.field("Heading", self.heading)
        self.pick("Shows", self.kind, list(core.GROUP_KINDS.values()),
                  state="readonly").bind("<<ComboboxSelected>>", self.sync)
        self.tag_box = self.pick("Which tag", self.tag, self.known)
        self.field("How many", self.count, "in an article that is in a series", width=6)
        self.alone_entry = self.field(
            "If no series", self.alone,
            "in an article that is not in one; 0 leaves the group out", width=6)
        self.tick("Show this group", self.on)

    def pick(self, label, var, values, **more):
        row = tk.Frame(self.form)
        row.pack(fill="x", pady=2)
        tk.Label(row, text=label, width=20, anchor="w").pack(side="left")
        box = ttk.Combobox(row, textvariable=var, values=values, width=46, **more)
        box.pack(side="left")
        return box

    def chosen(self):
        return next((k for k, text in core.GROUP_KINDS.items()
                     if text == self.kind.get()), "topic")

    def sync(self, _event=None):
        """Only what this kind of group uses can be filled in."""
        kind = self.chosen()
        self.tag_box.configure(state="normal" if kind == "tag" else "disabled")
        self.alone_entry.configure(
            state="disabled" if kind in core.SERIES_KINDS else "normal")

    def describe(self, row):
        shows = core.GROUP_KINDS[row["kind"]]
        if row["kind"] == "tag":
            shows = f"articles tagged \u201c{row['tag']}\u201d"
        return (row["heading"], shows, row["count"],
                "\u2013" if row["kind"] in core.SERIES_KINDS else row["alone"],
                "yes" if row["on"] else "no")

    def load(self, row):
        self.heading.set(row["heading"])
        self.kind.set(core.GROUP_KINDS[row["kind"]])
        self.tag.set(row["tag"])
        self.count.set(str(row["count"]))
        self.alone.set(str(row["alone"]))
        self.on.set(row["on"])
        self.sync()

    def store(self, row):
        number = lambda var: int(var.get()) if var.get().strip().isdecimal() else 0
        row.update(heading=self.heading.get().strip(), kind=self.chosen(),
                   tag=self.tag.get().strip(), count=min(12, number(self.count)),
                   alone=min(12, number(self.alone)), on=self.on.get())

    def blank(self, id_):
        return {"id": id_, "on": True, "heading": "", "kind": "topic", "tag": "",
                "count": 2, "alone": 2}

    def defaults(self):
        return core.merged_groups(None)

    def problem(self):
        for row in self.rows:
            if not row["on"]:
                continue
            if not row["heading"]:
                return row["id"], "Give this group a heading."
            if row["kind"] == "tag" and not row["tag"]:
                return row["id"], "Say which tag this group shows."
            if not row["count"] and (row["kind"] in core.SERIES_KINDS
                                     or not row["alone"]):
                return row["id"], ("Say how many articles this group shows, or untick "
                                   "\u201cShow this group\u201d.")
        return None

    def write(self, data):
        data["groups"] = self.rows


class OwnCss(tk.Toplevel):
    """CSS of the editor's own, carried at the end of the stylesheet."""

    def __init__(self, parent, opts, on_save):
        super().__init__(parent)
        self.on_save = on_save
        self.title("Your own CSS")
        self.minsize(820, 560)
        self.transient(parent)
        tk.Label(self, text="Your own CSS", font=("Helvetica", 13, "bold"),
                 anchor="w").pack(fill="x", padx=18, pady=(16, 2))
        tk.Label(self, anchor="w", justify="left", fg="#666", wraplength=770, text=(
            "Added to the end of the article stylesheet, so it overrides anything "
            "before it and comes along with every copy. It also shows in the .html "
            "you check and in the preview. Double-click a class to start a rule "
            "for it.")).pack(fill="x", padx=18, pady=(0, 8))
        foot = tk.Frame(self)
        foot.pack(side="bottom", fill="x", padx=18, pady=14)
        tk.Button(foot, text="Preview in browser", width=17,
                  command=self.preview).pack(side="left")
        tk.Button(foot, text="Cancel", width=9, command=self.destroy).pack(side="right")
        tk.Button(foot, text="Save", width=9, command=self.save).pack(side="right", padx=8)
        side = tk.Frame(self)
        side.pack(side="right", fill="y", padx=(8, 18))
        tk.Label(side, text="Classes", anchor="w").pack(fill="x")
        self.classes = core.css_classes(opts)
        self.listbox = tk.Listbox(side, width=36, activestyle="none")
        self.listbox.pack(fill="both", expand=True)
        for name, label in self.classes:
            self.listbox.insert("end", f"{label}  (.{name})")
        self.listbox.bind("<Double-Button-1>", self.insert)
        self.box = scrolledtext.ScrolledText(self, wrap="none", font="TkFixedFont",
                                             padx=10, pady=8, undo=True, width=60)
        self.box.pack(side="left", fill="both", expand=True, padx=(18, 0))
        self.box.insert("1.0", opts.get("custom_css") or "")
        self.geometry(f"+{parent.winfo_rootx() + 30}+{parent.winfo_rooty() + 20}")

    def insert(self, _event=None):
        chosen = self.listbox.curselection()
        if not chosen:
            return
        before = self.box.get("1.0", "end").strip()
        self.box.insert("end", ("\n" if before else "")
                        + f".cbm-article .{self.classes[chosen[0]][0]} {{\n  \n}}\n")
        self.box.mark_set("insert", "end-3l lineend")
        self.box.see("end")
        self.box.focus_set()

    def checked(self):
        css = self.box.get("1.0", "end").strip()
        wrong = core.css_problem(css)
        if wrong:
            messagebox.showwarning(
                "This CSS has a mistake in it",
                wrong + "\n\nSquarespace would refuse to save the whole stylesheet.",
                parent=self)
            return None
        return css

    def preview(self):
        css = self.checked()
        if css is not None:
            opts = core.options()
            opts["custom_css"] = css
            open_preview(opts)

    def save(self):
        css = self.checked()
        if css is None:
            return
        data = core.load_settings()
        data["custom_css"] = css
        core.save_settings(data)
        self.destroy()
        self.on_save()


def open_preview(opts):
    """Write a sample article with these settings and open it."""
    import tempfile
    import webbrowser
    target = pathlib.Path(tempfile.gettempdir()) / "cbm-style-preview.html"
    target.write_text(core.sample_article(opts), encoding="utf-8")
    webbrowser.open(target.as_uri())


class StylePanel(tk.Toplevel):
    """
    Every style an article uses, laid out by element. The controls are built
    from core.STYLE_SCHEMA, so adding one there is enough.
    """

    def __init__(self, parent, on_save):
        super().__init__(parent)
        self.on_save = on_save
        self.title("Article styles")
        self.minsize(700, 620)
        self.transient(parent)
        self.values = core.style_values()
        self.vars = {}

        top = tk.Frame(self)
        top.pack(fill="x", padx=18, pady=(16, 6))
        tk.Label(top, text="Article styles", font=("Helvetica", 13, "bold"),
                 anchor="w").pack(fill="x")
        tk.Label(top, anchor="w", justify="left", fg="#666", wraplength=500,
                 text=("These produce the stylesheet that goes into Squarespace's "
                       "Custom CSS. Once it is there, a change here and a fresh "
                       "paste restyles every article on the site, including ones "
                       "published long ago.")).pack(fill="x")

        # Packed before the scrolling area so they keep the bottom edge rather
        # than sitting in whatever room the list leaves beside it.
        foot = tk.Frame(self)
        foot.pack(side="bottom", fill="x", padx=18, pady=14)
        tk.Button(foot, text="Reset to defaults", width=16,
                  command=self.reset).pack(side="left")
        tk.Button(foot, text="Preview in browser", width=17,
                  command=self.preview).pack(side="left", padx=8)
        tk.Button(foot, text="Close", width=9, command=self.destroy).pack(side="right")
        tk.Button(foot, text="Save", width=9,
                  command=self.save).pack(side="right", padx=8)

        # a scrolling area, since there are a lot of controls; the rows take
        # the canvas's full width, or the right-hand choices are cut off
        canvas = tk.Canvas(self, highlightthickness=0, height=420, width=640)
        bar = tk.Scrollbar(self, orient="vertical", command=canvas.yview)
        inner = tk.Frame(canvas)
        inner.bind("<Configure>",
                   lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        window = canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.bind("<Configure>",
                    lambda e: canvas.itemconfigure(window, width=e.width))
        canvas.configure(yscrollcommand=bar.set)
        canvas.pack(side="left", fill="both", expand=True, padx=(18, 0), pady=8)
        bar.pack(side="right", fill="y", pady=8)

        for group, items in core.STYLE_SCHEMA:
            tk.Label(inner, text=group, font=("Helvetica", 11, "bold"),
                     anchor="w").pack(fill="x", pady=(12, 2))
            for key, label, kind, _default in items:
                self.add_control(inner, key, label, kind)


    def add_control(self, parent, key, label, kind):
        row = tk.Frame(parent)
        row.pack(fill="x", pady=1)
        value = self.values.get(key)
        if kind == "bool":
            var = tk.BooleanVar(value=bool(value))
            tk.Checkbutton(row, text=label, variable=var, anchor="w").pack(
                side="left", fill="x", expand=True)
        elif kind in ("align", "align_none", "underline"):
            var = tk.StringVar(value=str(value))
            tk.Label(row, text=label, width=22, anchor="w").pack(side="left")
            choices = [("left", "Left"), ("center", "Centred"), ("right", "Right")]
            if kind == "align_none":
                choices.append(("none", "Site decides"))
            if kind == "underline":
                choices = [("underline", "Underline"), ("none", "No underline"),
                           ("site", "Site decides")]
            for val, text in choices:
                tk.Radiobutton(row, text=text, value=val, variable=var).pack(side="left")
        elif kind in ("color", "color_byline"):
            tk.Label(row, text=label, width=22, anchor="nw").pack(side="left", anchor="n")
            box = tk.Frame(row)
            box.pack(side="left", fill="x")
            var = ColorChoice(box, value, with_byline=kind == "color_byline")
        elif kind == "text":
            var = tk.StringVar(value=str(value))
            tk.Label(row, text=label, width=22, anchor="w").pack(side="left")
            tk.Entry(row, textvariable=var, width=26).pack(side="left")
        else:
            var = tk.StringVar(value=str(value))
            tk.Label(row, text=label, width=22, anchor="w").pack(side="left")
            step = {"em": 0.05, "num": 0.1, "pct": 1, "px": 1, "in": 0.05,
                    "weight": 100}.get(kind, 1)
            tk.Spinbox(row, from_=0, to=2000, increment=step, width=8,
                       textvariable=var).pack(side="left")
            tk.Label(row, text={"em": "em", "pct": "%", "px": "px", "in": "in",
                                "num": "", "weight": ""}.get(kind, ""),
                     fg="#888").pack(side="left", padx=4)
        self.vars[key] = (var, kind)

    def collect(self):
        out = {}
        for key, (var, kind) in self.vars.items():
            raw = var.get()
            if kind == "bool":
                out[key] = bool(raw)
            elif kind in ("align", "align_none", "underline", "text",
                          "color", "color_byline"):
                out[key] = str(raw)
            else:
                try:
                    number = float(raw)
                except (TypeError, ValueError):
                    number = float(core.STYLE_DEFAULTS[key])
                out[key] = int(number) if number == int(number) else number
        return out

    def colors_valid(self):
        """A typed colour must be a hex code, or the stylesheet would quietly
        ignore it and fall back to the text colour."""
        for key, (var, kind) in self.vars.items():
            if kind in ("color", "color_byline"):
                value = var.get()
                if value not in ("text", "link", "byline") and \
                        not core.HEX_COLOR.match(value):
                    messagebox.showwarning(
                        "Not a colour",
                        f"“{value}” is not a colour code. Use # and six "
                        "letters or digits, such as #FFFFFF for white, or press "
                        "Choose… to pick one.")
                    return False
        return True

    def reset(self):
        if not messagebox.askyesno("Reset styles",
                                   "Put every style back to the way it comes "
                                   "out of the box?"):
            return
        for key, (var, kind) in self.vars.items():
            var.set(core.STYLE_DEFAULTS[key])

    def preview(self):
        if not self.colors_valid():
            return
        opts = core.options()
        opts["style"] = self.collect()
        opts["heading_align"] = opts["style"].get("heading_align", "none")
        open_preview(opts)

    def save(self):
        if not self.colors_valid():
            return
        data = core.load_settings()
        style = self.collect()
        data["style"] = style
        data["heading_align"] = style.get("heading_align", "none")
        core.save_settings(data)
        self.destroy()
        self.on_save()


# -------------------------------------------------------------- the window --

class App:
    def __init__(self, root, opening=()):
        self.root = root
        self.paths = [pathlib.Path(p) for p in opening]
        self.template = core.remembered_template()
        self.opts = core.options()
        self.last_output = None
        root.title(f"CBM Article Converter  -  {core.VERSION}")
        root.minsize(680, 520)

        self.build_menu()

        tk.Label(root, text="Article to Squarespace HTML",
                 font=("Helvetica", 16, "bold"), anchor="w").pack(
                 fill="x", padx=16, pady=(16, 2))
        tk.Label(root, anchor="w", justify="left", fg="#555",
                 text=("Choose a Word document (.docx) or an InDesign export (.html),\n"
                       "or drop one onto this application.")
                 ).pack(fill="x", padx=16)

        row = tk.Frame(root)
        row.pack(fill="x", padx=16, pady=10)
        self.choose_btn = tk.Button(row, text="Choose Article…", width=17,
                                    command=self.choose)
        self.choose_btn.pack(side="left")
        self.convert_btn = tk.Button(row, text="Convert", width=12,
                                     state="disabled", command=self.start)
        self.convert_btn.pack(side="left", padx=8)
        self.styles_btn = tk.Button(row, text="Apply Styles to DOCX", width=20,
                                    command=self.add_styles)
        self.styles_btn.pack(side="left", padx=(0, 8))

        self.chosen = tk.Label(root, text="Nothing chosen yet", anchor="w", fg="#555")
        self.chosen.pack(fill="x", padx=16)

        trow = tk.Frame(root)
        trow.pack(fill="x", padx=16, pady=(8, 0))
        self.template_label = tk.Label(trow, anchor="w", fg="#555")
        self.template_label.pack(side="left", fill="x", expand=True)
        tk.Button(trow, text="Change…", command=self.pick_template).pack(side="right")
        self.show_template()

        self.log = scrolledtext.ScrolledText(root, height=15, wrap="word",
                                             state="disabled", font="TkFixedFont")
        self.log.pack(fill="both", expand=True, padx=16, pady=(10, 16))

        self.say(f"Version {core.VERSION}. Ready.")
        if self.paths:
            self.accept(self.paths)
            self.root.after(250, self.ask_about_dropped)
        if self.opts.get("check_at_startup", True):
            self.root.after(800, self.check_updates_quietly)

    def ask_about_dropped(self):
        """An article arrived by being dropped on the app. Confirm first."""
        names = [p.name for p in self.paths]
        choice = DroppedFiles(self.root, names, core.non_default(self.opts)).result
        if choice == "convert":
            self.start()
        elif choice is None:
            self.paths = []
            self.chosen.config(text="Nothing chosen yet", fg="#555")
            self.convert_btn.config(state="disabled")
            self.say("Cancelled. Nothing was converted.")
        else:
            self.say("Ready when you are. Press Convert.")

    # ---------------------------------------------------------------- menu --
    def build_menu(self):
        bar = tk.Menu(self.root)

        prefs = tk.Menu(bar, tearoff=0)
        prefs.add_command(label="Preferences…", command=self.open_preferences)
        prefs.add_command(label="Styles and what they become…",
                          command=self.open_rules)
        prefs.add_command(label="Above the code…", command=self.open_header)
        prefs.add_command(label="Tags…", command=self.open_tags)
        prefs.add_separator()
        self.auto_check = tk.BooleanVar(
            value=self.opts.get("check_at_startup", True))
        prefs.add_checkbutton(label="Check for updates at startup",
                              variable=self.auto_check,
                              command=self.save_auto_check)
        self.ask_details_on = tk.BooleanVar(value=self.opts["ask_details"])
        prefs.add_checkbutton(label="Ask for series and topics when converting",
                              variable=self.ask_details_on,
                              command=self.save_ask_details)
        prefs.add_separator()
        prefs.add_command(label="Styles to copy from the template\u2026",
                          command=self.choose_styles)
        prefs.add_command(label="Desktop shortcut\u2026",
                          command=self.desktop_shortcut)
        prefs.add_separator()
        prefs.add_command(label="Reset everything to defaults",
                          command=self.reset_defaults)
        bar.add_cascade(label="Preferences", menu=prefs)

        designer = tk.Menu(bar, tearoff=0)
        designer.add_command(label="Article styles\u2026", command=self.open_styles)
        designer.add_command(label="Your own CSS…", command=self.open_css)
        designer.add_command(label="Copy the article stylesheet\u2026",
                             command=self.show_stylesheet)
        designer.add_separator()
        designer.add_command(label="Place the pictures\u2026", command=self.place_pictures)
        designer.add_command(label="Build a card\u2026", command=self.build_card)
        designer.add_command(label="Groups after each article\u2026",
                             command=self.open_groups)
        designer.add_command(label="Copy the script for those groups\u2026",
                             command=self.show_more_script)
        designer.add_command(label="Metadata for an older article\u2026",
                             command=self.older_articles)
        bar.add_cascade(label="Designer", menu=designer)

        helpmenu = tk.Menu(bar, tearoff=0)
        for label, filename in core.DOCUMENTS:
            helpmenu.add_command(label=label,
                                 command=lambda f=filename, l=label: self.open_guide(f, l))
        helpmenu.add_separator()
        helpmenu.add_command(label="Check for updates", command=self.check_updates)
        helpmenu.add_command(label="About", command=self.about)
        bar.add_cascade(label="Help", menu=helpmenu)

        self.root.config(menu=bar)

    def open_preferences(self):
        Preferences(self.root, self.opts, self.preferences_saved)

    def open_rules(self):
        StyleRules(self.root, self.opts["style_rules"], self.preferences_saved)

    def open_header(self):
        HeaderSections(self.root, self.opts["header"], self.preferences_saved)

    def open_tags(self):
        self.opts = core.options()           # conversions add to the list
        TagList(self.root, self.opts["tags"], self.opts["articles_url"],
                self.preferences_saved)

    def open_groups(self):
        self.opts = core.options()
        ArticleGroups(self.root, self.opts["groups"], self.opts["tags"],
                      self.groups_saved)

    def groups_saved(self):
        self.opts = core.options()
        self.say("")
        self.say("Groups saved. Paste the new script into Squarespace for the "
                 "change to reach the site.")
        self.show_more_script()

    def open_css(self):
        OwnCss(self.root, self.opts, self.styles_saved)

    def preferences_saved(self):
        self.opts = core.options()
        self.say("")
        self.say("Preferences saved.")
        self.describe_settings()

    def describe_settings(self):
        changed = core.non_default(self.opts)
        if changed:
            for item in changed:
                self.say(f"    {item}")
        else:
            self.say("    everything at its default")

    def reset_defaults(self):
        if not messagebox.askyesno(
                "Reset everything",
                "Put every setting back to the way it comes out of the box?\n\n"
                "That includes any styles, sections above the code, groups, tags "
                "and CSS of your own.\n\n"
                "The house template is remembered separately and is not affected."):
            return
        data = core.load_settings()
        template = data.get("template")
        core.save_settings({"template": template} if template else {})
        self.opts = core.options()
        self.auto_check.set(self.opts.get("check_at_startup", True))
        self.ask_details_on.set(self.opts["ask_details"])
        self.say("")
        self.say("Everything reset to defaults.")

    def open_styles(self):
        StylePanel(self.root, self.styles_saved)

    def styles_saved(self):
        self.opts = core.options()
        self.say("")
        self.say("Article styles saved. Copy the stylesheet into Custom CSS "
                 "for the change to reach the site.")

    def show_stylesheet(self):
        """The stylesheet to paste into Squarespace's Custom CSS."""
        css = core.article_css(self.opts, wrap=False)
        note = (f"Paste this into Design \u203a Custom CSS on the site.\n"
                f"Generated by version {core.VERSION}.\n"
                f"Anything you write outside the BEGIN and END lines is yours "
                f"and survives a fresh paste.")
        CopyWindow(self.root, "Article stylesheet", css, note)

    def show_more_script(self):
        """The site-wide script behind the groups after each article."""
        CopyWindow(
            self.root, "The script for the groups after each article",
            core.more_script(self.opts),
            "Paste this into Squarespace's Settings \u203a Advanced \u203a Code "
            "Injection, in the Footer box, below anything already there. If an earlier "
            "one is there, replace all of it, from its <script> line to its </script> "
            "line; its second line names this converter. Once is enough for the whole "
            "site. The groups go by the tags on each post, and their look comes from "
            "the article stylesheet in Custom CSS.")

    def place_pictures(self):
        """Put uploaded pictures into a converted article."""
        start = str(self.last_output) if self.last_output else ""
        chosen = filedialog.askopenfilename(
            title="Choose the converted article (.txt)",
            initialfile=pathlib.Path(start).name if start else "",
            initialdir=str(pathlib.Path(start).parent) if start else "",
            filetypes=[("Converted article", "*.txt *.html"), ("All files", "*.*")])
        if not chosen:
            return
        text = pathlib.Path(chosen).read_text(encoding="utf-8", errors="replace")
        waiting = core.pictures_awaiting(text)
        if not waiting:
            messagebox.showinfo(
                "Nothing waiting",
                "That article has no picture markers in it. Either it has no "
                "pictures, or they have already been placed.")
            return
        PicturePlacer(self.root, pathlib.Path(chosen), text, waiting, self.say)

    def build_card(self):
        """A link card for an article, to paste onto a profile page."""
        CardBuilder(self.root, self.say)

    def older_articles(self):
        OlderArticles(self.root, core.options()["articles_url"], self.say)

    def open_guide(self, filename, label):
        path = core.document_path(filename)
        if path is None:
            messagebox.showinfo(
                "Not included",
                "That document did not come with this copy of the app. "
                f"It is in the repository: {core.RELEASES_PAGE}")
            return
        GuideWindow(self.root, label,
                    path.read_text(encoding="utf-8", errors="replace"))

    def about(self):
        messagebox.showinfo(
            "CBM Article Converter",
            f"Version {core.VERSION}\n\n"
            "Turns a finished article into HTML for a Squarespace Code Block.\n\n"
            f"{core.RELEASES_PAGE}")

    def save_auto_check(self):
        data = core.load_settings()
        data["check_at_startup"] = bool(self.auto_check.get())
        core.save_settings(data)
        self.opts = core.options()

    def save_ask_details(self):
        data = core.load_settings()
        data["ask_details"] = bool(self.ask_details_on.get())
        core.save_settings(data)
        self.opts = core.options()

    # ------------------------------------------------------------------ ui --
    def say(self, text):
        self.root.after(0, self._say, text)

    def _say(self, text):
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def show_template(self):
        if self.template:
            self.template_label.config(text=f"House template: {self.template.name}",
                                       fg="#333")
        else:
            self.template_label.config(text="House template: none chosen yet", fg="#999")

    def pick_template(self):
        path = filedialog.askopenfilename(
            title="Choose the house template",
            filetypes=[("Word templates", "*.dotx *.docx"), ("All files", "*.*")])
        if not path:
            return None
        self.template = pathlib.Path(path)
        core.remember_template(self.template)
        self.show_template()
        self.say(f"House template set to {self.template.name}. It will be remembered.")
        return self.template

    def accept(self, paths):
        self.paths = [pathlib.Path(p) for p in paths]
        self.chosen.config(
            text=self.paths[0].name if len(self.paths) == 1
            else f"{len(self.paths)} files chosen", fg="#000")
        self.convert_btn.config(state="normal")

    def choose(self):
        paths = filedialog.askopenfilenames(
            title="Choose one or more articles",
            filetypes=[("Articles", "*.docx *.html *.htm"),
                       ("Word documents", "*.docx"),
                       ("InDesign exports", "*.html *.htm"),
                       ("All files", "*.*")])
        if paths:
            self.accept(paths)

    # --------------------------------------------------------- house styles --
    def resolve_template(self):
        """
        The template shown in the window, used without asking: the window
        already says which it is, and Change is beside it. Only when there is
        none, or it has been moved or deleted since, is anyone interrupted.
        """
        if self.template and self.template.exists():
            return self.template
        if self.template:
            reason = (f"The house template is no longer where it was:\n\n"
                      f"{self.template}\n\nIt may have been moved or deleted. "
                      "Choose it again; the new place will be remembered.")
            self.template = None
            self.show_template()
        else:
            reason = ("No house template has been chosen yet.\n\nChoose the Word "
                      "template that holds the house styles. It will be "
                      "remembered, and shown in the window from then on.")
        if not messagebox.askokcancel("Choose a house template", reason):
            return None
        return self.pick_template()

    def add_styles(self):
        """Put the house styles into whichever Word documents are chosen."""
        if not self.paths:
            messagebox.showinfo(
                "Nothing chosen",
                "Choose an article first. Styles are applied to the Word "
                "documents among whatever is selected.")
            return
        word = [p for p in self.paths if p.suffix.lower() == ".docx"]
        other = [p for p in self.paths if p.suffix.lower() != ".docx"]
        if not word:
            messagebox.showwarning(
                "No Word documents",
                "Styles can only be applied to .docx files. Nothing chosen is "
                "one, so nothing has been done.")
            return
        if other:
            messagebox.showwarning(
                "Skipping some files",
                f"{len(other)} of the chosen files are not Word documents and "
                "will be skipped:\n\n"
                + "\n".join("  " + p.name for p in other[:6])
                + ("\n  …" if len(other) > 6 else ""))
        template = self.resolve_template()      # asked once, for the batch
        if not template:
            self.say("No template chosen; nothing done.")
            return
        names = core.remembered_style_choice(template)
        if names is None:
            # New template, or it has been edited since last time.
            self.pick_styles(template, lambda chosen:
                             self.apply_to(word, template, chosen))
            return
        self.apply_to(word, template, names)

    def pick_styles(self, template, then):
        rows = core.template_styles(template)
        if not rows:
            messagebox.showwarning(
                "Could not read it",
                "No styles could be read from that template. It may not be a "
                "Word template, or it may be damaged.")
            return
        chosen = core.remembered_style_choice(template)
        if chosen is None:
            chosen = [r["name"] for r in rows
                      if r["group"] in ("recognised", "preferred")]
        StylePicker(self.root, template, rows, set(chosen), then)

    def choose_styles(self):
        """Reopen the picker for the remembered template."""
        template = self.resolve_template()
        if not template:
            return
        self.pick_styles(template, lambda names: self.say(
            f"{len(names)} style(s) will be copied from {pathlib.Path(template).name}."))

    def apply_to(self, word, template, names):
        for path in word:
            self.say("")
            self.say(f"--- {path.name}")
            try:
                out, added, already = core.add_house_styles(
                    path, template, names=names)
            except Exception as exc:                      # noqa: BLE001
                self.say(f"    FAILED  {exc}")
                continue
            for name in already:
                self.say(f"    already there: {name}")
            if not out:
                self.say("    every house style is already in this document;")
                self.say("    no copy was made")
                continue
            for name in added:
                self.say(f"    added: {name}")
            self.say(f"    wrote {pathlib.Path(out).name}")
            self.say("    Open THAT file in Word and apply the styles. When the")
            self.say("    editing is done, choose it here and Convert.")

    # ------------------------------------------------------------- updates --
    def check_updates_quietly(self):
        threading.Thread(target=self._check_updates, args=(True,), daemon=True).start()

    def check_updates(self):
        threading.Thread(target=self._check_updates, daemon=True).start()

    def _check_updates(self, quiet=False):
        try:
            newer = core.check_for_update()
        except core.UpdateError as exc:
            self.say("")
            self.say(f"Update check: {exc}")
            return
        if not newer:
            if quiet:
                self.say(f"Checked for updates: {core.VERSION} is the newest.")
            else:
                self.say("")
                self.say(f"Version {core.VERSION} is the newest there is.")
            return
        self.root.after(0, self.offer_update, newer)

    def offer_update(self, newer):
        notes = newer["notes"]
        if len(notes) > 700:
            notes = notes[:700].rstrip() + "…"
        size = newer.get("asset_size") or 0
        size_text = f"  ({size / 1048576:.1f} MB)" if size else ""
        message = (f"Version {newer['version']} is available. "
                   f"You are running {core.VERSION}.\n\n"
                   + (notes + "\n\n" if notes else "")
                   + (f"Download {newer['asset_name']}{size_text}?\n\n"
                      if newer.get("asset_url") else
                      "That release has no download for this kind of machine.\n\n")
                   + "It is saved alongside this one rather than replacing it, "
                     "so you can go back if you need to. The folder this app is "
                     "in is offered first; anywhere else is fine.")
        if not newer.get("asset_url"):
            messagebox.showinfo("A newer version exists", message)
            self.say(f"Version {newer['version']} is available: {newer['page']}")
            return
        if not messagebox.askyesno("A newer version is available", message):
            self.say(f"Update declined. It remains at {newer['page']}")
            return
        folder = filedialog.askdirectory(
            title="Where should it be saved?",
            initialdir=str(core.app_folder()))
        if not folder:
            return
        self.say("")
        self.say(f"Downloading {newer['asset_name']}…")
        threading.Thread(target=self._download, args=(newer, folder),
                         daemon=True).start()

    def _download(self, newer, folder):
        try:
            saved = core.download_update(newer["asset_url"], folder,
                                         newer["asset_name"])
        except core.UpdateError as exc:
            self.say(f"    {exc}")
            return
        self.say(f"    saved to {saved}")
        self.say("    Close this window and open the new version.")
        self.root.after(0, self.offer_shortcut, saved)

    def offer_shortcut(self, target):
        """After a download, offer to point the Desktop shortcut at it."""
        target = pathlib.Path(target)
        if target.suffix.lower() == ".zip":
            self.say("    Expand the zip, then use Preferences \u203a Desktop "
                     "shortcut to point at the app.")
            return
        # Only offered when a shortcut to an older version is already there.
        # Someone who does not use shortcuts is never asked; one can still be
        # made deliberately from Preferences > Desktop shortcut.
        old = core.existing_shortcuts()
        if not old:
            return
        question = (f"Replace the Desktop shortcut with one to "
                    f"{target.name}?\n\nThese would be removed:\n"
                    + "\n".join("  " + o.name for o in old))
        if not messagebox.askyesno("Desktop shortcut", question):
            return
        self.make_shortcut(target, old)

    def make_shortcut(self, target, old=()):
        try:
            link = core.make_shortcut(target, replace=old)
        except core.ShortcutError as exc:
            self.say(f"    Shortcut not made: {exc}")
            return
        self.say(f"    Desktop shortcut now points at {pathlib.Path(target).name}")
        for item in old:
            self.say(f"    removed the old shortcut {item.name}")
        return link

    def desktop_shortcut(self):
        """Point the Desktop shortcut at a chosen copy of the app."""
        if sys.platform == "darwin":
            chosen = filedialog.askdirectory(
                title="Choose the app (the .app bundle)")
        else:
            chosen = filedialog.askopenfilename(
                title="Choose the app",
                filetypes=[("Application", "*.exe"), ("All files", "*.*")])
        if not chosen:
            return
        old = [o for o in core.existing_shortcuts()]
        if old and not messagebox.askyesno(
                "Desktop shortcut",
                "Replace the shortcut already on the Desktop?\n\n"
                + "\n".join("  " + o.name for o in old)):
            old = []
        self.say("")
        self.make_shortcut(chosen, old)

    # ------------------------------------------------------------- working --
    def start(self):
        if not self.paths:
            return
        self.choose_btn.config(state="disabled")
        self.convert_btn.config(state="disabled", text="Working…")
        threading.Thread(target=self.run, daemon=True).start()

    def ask_pdf(self, article):
        """Only asked when the PDF block is switched on in Preferences."""
        answer = {}
        done = threading.Event()

        def ask():
            answer["value"] = PdfPrompt(
                self.root, article, core.pdf_name_from(article)).result
            done.set()

        self.root.after(0, ask)
        done.wait()
        return answer.get("value")

    def ask_details(self, article, title, found):
        """Series, part and topics, unless switched off under Preferences."""
        answer = {}
        done = threading.Event()

        def ask():
            try:
                answer["value"] = DetailsPrompt(self.root, article, title, found).result
            finally:
                done.set()                # or the conversion would wait for ever

        self.root.after(0, ask)
        done.wait()
        return answer.get("value")

    def ask_orphans(self, texts):
        answer = {}
        done = threading.Event()

        def ask():
            answer["value"] = self._ask_orphans(texts)
            done.set()

        self.root.after(0, ask)
        done.wait()
        return answer.get("value", False)

    def _ask_orphans(self, texts):
        lines = "\n\n".join(f"{i}.  {t}" for i, t in enumerate(texts, 1))
        return messagebox.askyesno(
            "Pull quotes that do not match",
            f"{len(texts)} pull quote(s) match no paragraph in this article:\n\n"
            f"{lines}\n\n"
            "Usually the sentence was tidied when it was copied into the side bar. "
            "Mark additions with [brackets] and cuts with an ellipsis and they will "
            "still match.\n\n"
            "Leave these quotes out and carry on?\n"
            "Choosing No abandons this file and writes nothing.")

    def run(self):
        done = failed = 0
        for path in self.paths:
            self.say("")
            self.say(f"--- {path.name}")
            try:
                pdf = self.ask_pdf(path) if self.opts["include"].get("pdf") else None
                html, meta, log = core.convert(
                    path, decide_orphans=lambda t: self.ask_orphans(t),
                    opts=self.opts, pdf_file=pdf,
                    decide_details=(lambda title, found, path=path:
                                    self.ask_details(path, title, found))
                    if self.opts["ask_details"] else None)
                for line in log:
                    self.say("    " + line)
                if html is None:
                    self.say("    nothing written")
                    failed += 1
                    continue
                out_html, out_txt, pictures = core.write_outputs(
                    path, html, self.opts, meta.get("pictures") or [])
                self.say(f"    wrote {out_html.name}")
                self.say(f"    wrote {out_txt.name}")
                if pictures:
                    self.say(f"    saved {len(pictures)} picture(s) to "
                             f"{pictures[0].parent.name}")
                    self.say("    Upload those, then use Designer \u203a Place "
                             "the pictures to put them into the article.")
                    self.last_output = out_txt
                if out_html.parent != path.parent:
                    self.say(f"    in {out_html.parent}")
                new = core.remember_tags(meta["new_tags"], meta["series"],
                                         meta["topics"])
                self.opts["tags"] = core.options()["tags"]
                if new:
                    self.say("    added to your list of tags: " + ", ".join(new))
                done += 1
            except Exception as exc:                      # noqa: BLE001
                self.say(f"    FAILED  {exc}")
                failed += 1
        self.say("")
        self.say(f"Finished: {done}    Failed or abandoned: {failed}")
        self.say("Open the .html to check the article; copy the code from the .txt.")
        self.root.after(0, self.finished)

    def finished(self):
        self.choose_btn.config(state="normal")
        self.convert_btn.config(state="normal", text="Convert")


def main():
    # Files dropped onto the application arrive as arguments.
    opening = [a for a in sys.argv[1:]
               if pathlib.Path(a).suffix.lower() in (".docx", ".html", ".htm")]
    root = tk.Tk()
    App(root, opening)
    root.mainloop()


if __name__ == "__main__":
    main()
