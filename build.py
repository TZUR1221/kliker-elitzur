# -*- coding: utf-8 -*-
"""
בניית "קליקר אליצור" — קובץ exe אחד, בלי התקנות על מחשב היעד.

    python build.py

מה נכנס לתוך הקובץ:
  · מפרש פייתון מלא (ולכן אין צורך בפייתון על מחשב האולם)
  · שלוש ספריות ה-DLL של היצרן מתוך `dll\\` (ולכן אין צורך
    ב-Trix Receiver)
  · `_build_cfg.py` — הכתובת ומפתח הגשר

⚠️ `dll\\` ו-`_build_cfg.py` **אינם ב-git**:
   ה-DLL הן של היצרן, והמפתח אינו דבר שמפרסמים. מי שבונה מחדש
   צריך להעמיד את שניהם בעצמו — ראה README.

⚠️ ה-DLL חייבות להיות x64, כמו הפייתון שבונה. ערבוב ביטים נכשל רק
   בזמן ריצה, בהודעה שאינה מרמזת על הסיבה.
"""
import os
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DLL = os.path.join(HERE, "dll")
NEEDED = ("rf21x-api.dll", "msvcr100.dll", "msvcp100.dll")
NAME = "KlikerElitzur"
OUT_HE = u"קליקר אליצור.exe"


def die(msg):
    sys.stdout.write(msg + u"\n")
    raise SystemExit(1)


def arch(path):
    with open(path, "rb") as f:
        d = f.read(1024)
    pe = struct.unpack_from("<I", d, 0x3C)[0]
    return {0x14C: "x86", 0x8664: "x64"}.get(struct.unpack_from("<H", d, pe + 4)[0], "?")


def main():
    if not os.path.isdir(DLL):
        die(u"חסרה תיקיית dll. העתק אליה את שלוש הספריות — ראה README.")
    for n in NEEDED:
        p = os.path.join(DLL, n)
        if not os.path.exists(p):
            die(u"חסר %s בתיקיית dll." % n)
        a = arch(p)
        if a != "x64":
            die(u"%s היא %s ולא x64. ה-exe לא יוכל לטעון אותה." % (n, a))
    if not os.path.exists(os.path.join(HERE, "_build_cfg.py")):
        die(u"חסר _build_cfg.py (BASE ו-KEY). ראה README.")

    args = [sys.executable, "-m", "PyInstaller", "--onefile", "--noconsole",
            "--clean", "--noconfirm", "--name", NAME,
            "--icon", os.path.join(HERE, "kliker.ico"),
            "--paths", HERE, "--hidden-import", "_build_cfg",
            "--hidden-import", "ui", "--hidden-import", "tkinter",
            "--add-data", os.path.join(HERE, "kliker.ico") + ";.",
            "--distpath", os.path.join(HERE, "dist"),
            "--workpath", os.path.join(HERE, "build"),
            "--specpath", os.path.join(HERE, "build")]
    for n in NEEDED:
        args += ["--add-binary", os.path.join(DLL, n) + ";dll"]
    args.append(os.path.join(HERE, "trix-bridge.py"))

    sys.stdout.write(u"בונה…\n")
    r = subprocess.run(args)
    if r.returncode:
        die(u"הבנייה נכשלה.")

    src = os.path.join(HERE, "dist", NAME + ".exe")
    dst = os.path.join(HERE, "dist", OUT_HE)
    if os.path.exists(dst):
        os.remove(dst)
    os.replace(src, dst)
    sys.stdout.write(u"נוצר: %s  (%.1f MB)\n" % (dst, os.path.getsize(dst) / 1048576.0))


if __name__ == "__main__":
    main()
