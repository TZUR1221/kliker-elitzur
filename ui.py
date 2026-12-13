# -*- coding: utf-8 -*-
"""
קליקר אליצור — החלון.

⚠️ tkinter ולא ספרייה חיצונית: היא בספריית התקן, נארזת עם
   PyInstaller בלי תוספות, ורצה על כל מחשב חלונות. כל חלופה
   גרפית הייתה מוסיפה עשרות מגה ותלות שצריך לתחזק.

⚠️ כל הטקסט מיושר לימין (anchor="e" / justify="right"). עברית
   בחלון שמיושר לשמאל נראית שבורה, וזו בדיוק הסיבה שהחלון הזה
   נבנה.

הלוגיקה עצמה אינה כאן — היא ב-trix-bridge.py, והחלון רק מריץ
אותה בחוט נפרד ומציג את מה שהיא מדווחת.
"""
import os
import queue
import subprocess
import sys
import threading

import tkinter as tk

# סימן כיוון ימין-לשמאל
RLM = "\u200f"
from tkinter import font as tkfont

BG = "#14181f"
CARD = "#1b212b"
INK = "#e8eef2"
DIM = "#8fa3ad"
GOLD = "#d9b85c"
GOOD = "#4fc07a"
BAD = "#e07070"
LINE = "#2a3240"


class App:
    def __init__(self, root, bridge):
        self.root = root
        self.bridge = bridge
        self.q = queue.Queue()
        self.rows = 0

        root.title("קליקר אליצור")
        root.configure(bg=BG)
        root.geometry("760x560")
        root.minsize(620, 440)
        try:
            ico = os.path.join(getattr(sys, "_MEIPASS", "."), "kliker.ico")
            if os.path.exists(ico):
                root.iconbitmap(ico)
        except Exception:
            pass

        big = tkfont.Font(family="Segoe UI", size=15, weight="bold")
        mid = tkfont.Font(family="Segoe UI", size=11)
        sml = tkfont.Font(family="Segoe UI", size=9)

        # ── ראש: חיווי החיבור ──
        head = tk.Frame(root, bg=CARD, padx=16, pady=12)
        head.pack(fill="x")
        self.dot = tk.Canvas(head, width=16, height=16, bg=CARD,
                             highlightthickness=0)
        self.dot.pack(side="right", padx=(0, 10))
        self.dotid = self.dot.create_oval(2, 2, 14, 14, fill=BAD, outline="")
        self.status = tk.Label(head, text="מתחבר…", font=big, bg=CARD, fg=INK,
                               anchor="e", justify="right")
        self.status.pack(side="right")

        # ── פרטים ──
        info = tk.Frame(root, bg=BG, padx=16, pady=10)
        info.pack(fill="x")
        self.v_round = self._row(info, "האירוע", mid)
        self.v_dev = self._row(info, "המקלט", mid)
        self.v_cnt = self._row(info, "לחיצות", mid)

        # ── כפתורים ──
        # ⚠️ נארזים **לפני** היומן המתרחב. כשהם נארזו אחריו הם
        #    נדחפו מחוץ לחלון ולא נראו — נתפס בצילום של החלון.
        bar = tk.Frame(root, bg=BG, padx=16, pady=12)
        bar.pack(side="bottom", fill="x")

        # ── יומן חי ──
        wrap = tk.Frame(root, bg=BG, padx=16)
        wrap.pack(fill="both", expand=True)
        tk.Label(wrap, text="לחיצות אחרונות", font=sml, bg=BG, fg=DIM,
                 anchor="e").pack(fill="x", pady=(4, 3))
        box = tk.Frame(wrap, bg=LINE)
        box.pack(fill="both", expand=True)
        self.txt = tk.Text(box, bg=CARD, fg=INK, font=("Segoe UI", 10),
                           relief="flat", padx=12, pady=8, wrap="none",
                           state="disabled", cursor="arrow")
        sb = tk.Scrollbar(box, command=self.txt.yview, bg=CARD)
        self.txt.configure(yscrollcommand=sb.set)
        sb.pack(side="left", fill="y")
        self.txt.pack(side="right", fill="both", expand=True, padx=1, pady=1)
        self.txt.tag_configure("r", justify="right")
        self.txt.tag_configure("ok", foreground=GOOD, justify="right")
        self.txt.tag_configure("no", foreground=DIM, justify="right")
        self.txt.tag_configure("er", foreground=BAD, justify="right")
        self.txt.tag_configure("hi", foreground=GOLD, justify="right")

        # ⚠️ הכפתורים האלה הם הדרך לפתוח את המסכים על מחשב
        #    האולם. אין מה להקליד ואין מה להעתיק.
        self.b_con = self._btn(bar, "פתח קונסולת מנחה",
                               lambda: self.open_url("console"))
        self.b_scr = self._btn(bar, "פתח מסך הקרנה",
                               lambda: self.open_url("screen"))
        self._btn(bar, "יומן", self.open_log)
        self._btn(bar, "נקה", self.clear)
        tk.Label(bar, text="אין לסגור את החלון במהלך האירוע",
                 font=sml, bg=BG, fg=DIM, anchor="e").pack(side="right", padx=10)

        self.root.after(80, self.pump)

    # ───────── עזרי בנייה ─────────
    def _row(self, parent, label, font):
        f = tk.Frame(parent, bg=BG)
        f.pack(fill="x", pady=2)
        tk.Label(f, text=label, font=("Segoe UI", 9), bg=BG, fg=DIM,
                 width=8, anchor="e").pack(side="right")
        v = tk.Label(f, text="—", font=font, bg=BG, fg=INK, anchor="e",
                     justify="right")
        v.pack(side="right", padx=(0, 8))
        return v

    def _btn(self, parent, text, cmd):
        b = tk.Button(parent, text=text, command=cmd, font=("Segoe UI", 10),
                      bg=CARD, fg=INK, activebackground=LINE, activeforeground=INK,
                      relief="flat", padx=14, pady=6, cursor="hand2",
                      highlightthickness=1, highlightbackground=LINE)
        b.pack(side="left", padx=4)
        return b

    # ───────── פעולות ─────────
    def open_log(self):
        d = self.bridge.LOG_DIR
        try:
            if not os.path.isdir(d):
                os.makedirs(d)
            os.startfile(d)                      # noqa: S606 — חלונות בלבד
        except Exception:
            subprocess.Popen(["explorer", d])

    def open_url(self, which):
        url = self.bridge.STATE.get(which) or ""
        if not url:
            self.put("עוד לא ידוע איזה אירוע פעיל — רגע ונסה שוב.")
            return
        import webbrowser
        webbrowser.open(url)
        self.put("נפתח בדפדפן: %s"
                 % ("קונסולת המנחה" if which == "console" else "מסך ההקרנה"))

    def clear(self):
        self.txt.configure(state="normal")
        self.txt.delete("1.0", "end")
        self.txt.configure(state="disabled")
        self.rows = 0

    def put(self, line):
        self.q.put(line)

    # ───────── לולאת הרענון ─────────
    def pump(self):
        try:
            while True:
                line = self.q.get_nowait()
                self._append(line)
        except queue.Empty:
            pass
        st = self.bridge.STATE
        self.v_round.config(text=RLM + (st.get("round") or "—"))
        self.v_dev.config(text=RLM + (st.get("device") or "—"))
        self.v_cnt.config(text="%d נקלטו · %d נספרו"
                               % (st.get("sent", 0), st.get("ok", 0)))
        live = st.get("live")
        self.dot.itemconfig(self.dotid, fill=GOOD if live else BAD)
        # ⚠️ קצר בכוונה. שורת מצב שמכילה משפט שגיאה שלם נקראת
        #    כג׳יבריש מול אולם; הפירוט המלא יושב ביומן שמתחת.
        msg = st.get("fail") or ""
        if len(msg) > 44:
            msg = msg[:42] + "…"
        self.status.config(text=RLM + ("מאזין ללחיצות" if live
                                       else (msg or "אינו מחובר")),
                           fg=INK if live else BAD)
        self.root.after(120, self.pump)

    def _append(self, line):
        tag = "r"
        if "✓" in line:
            tag = "ok"
        elif "✗" in line or "⚠" in line:
            tag = "er"
        elif "·" in line:
            tag = "no"
        elif "נרשם" in line or "עברתי" in line:
            tag = "hi"
        self.txt.configure(state="normal")
        # ⚠️ החדש למעלה. באולם מסתכלים על השורה העליונה, לא גוללים.
        # ⚠️ RLM בתחילת כל שורה. tkinter אינו מריץ את אלגוריתם
        #    הדו-כיווניות, ובלעדיו "מחובר ל-USB" הוצג כ-"USB-מחובר ל".
        self.txt.insert("1.0", RLM + line + "\n", tag)
        self.rows += 1
        if self.rows > 400:
            self.txt.delete("300.0", "end")
            self.rows = 300
        self.txt.configure(state="disabled")


def run(bridge):
    """פותח את החלון ומריץ את הגשר בחוט נפרד."""
    root = tk.Tk()
    app = App(root, bridge)
    bridge.UI = app.put
    bridge.NO_INPUT = True

    def worker():
        try:
            bridge.main()
        except SystemExit as e:
            if e.code not in (0, None):
                bridge.STATE["fail"] = str(e.code)
                app.put("✗ %s" % e.code)
        except Exception:
            import traceback
            tb = traceback.format_exc()
            bridge.log_only(tb)
            bridge.STATE["fail"] = tb.strip().splitlines()[-1]
            app.put("✗ תקלה — ראה את היומן")
        bridge.STATE["live"] = False

    threading.Thread(target=worker, daemon=True).start()
    root.mainloop()
