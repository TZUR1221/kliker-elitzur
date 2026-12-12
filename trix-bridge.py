#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
גשר השלטים — מחשב הכיתה.

קורא את מקלט ה-Enjoy RF21x דרך ה-SDK של היצרן, ומזין כל לחיצה לסבב
הכיתה בטריוויה. רץ בחלון אחד, בלי התקנה, בלי ספריות חיצוניות.

    python trix-bridge.py --id 3f9a2c7b1d4e5068

מאיפה ה-DLL: הוא מגיע עם Trix Receiver ויושב ב-
  %LOCALAPPDATA%\\Programs\\trix-receiver\\resources\\app.asar.unpacked\\build\\Release
לכן על מחשב הכיתה צריכה להיות התוכנה מותקנת (או ה-SDK מ-ENJOY).

שלוש מלכודות שעלו בבדיקות, וכולן כאן בקוד:
  /!\\ חובה לסגור את Trix Receiver. כל לחיצה נמסרת **פעם אחת** למי
      שדגם אותה ראשון, ושני תהליכים שדוגמים יחד גונבים זה מזה.
  /!\\ rf21x_getRawData אינה מחזירה char* — קריאה כזו מפילה את התהליך
      ב-access violation בדיוק כשמגיעה ההודעה הראשונה. משתמשים
      ב-getData בלבד.
  /!\\ לכל פונקציה שמקבלת מחוון חייבים argtypes, אחרת ctypes נופל
      ב-"int too long to convert" בסגירה.
  /!\\ quizType: טריקס שולחת 2 ("בחירה בודדת") ואצלנו זה החזיר אפס
      הודעות; מה שעובד הוא 3. startQuiz מחזיר 1 בשניהם, ולכן ההחזרה
      אינה ראיה לכלום.
"""
import argparse
import ctypes
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

DEFAULT_BASE = "https://mosadnet.com/hanukkah"
DEFAULT_DLL = os.path.join(
    os.environ.get("LOCALAPPDATA", ""), "Programs", "trix-receiver",
    "resources", "app.asar.unpacked", "build", "Release")
DEFAULT_KEY = ""

# ───────── מצב ארוז (exe) ─────────
# ⚠️ על מחשב האולם אין פייתון, אין Trix Receiver, ואין את
#    הנתיב שמתחת ל-LOCALAPPDATA. שלוש ה-DLL ארוזות בתוך ה-exe
#    ו-PyInstaller פורש אותן לתיקייה זמנית (sys._MEIPASS).
#    הכתובת והמפתח נצרבים גם הם, כדי שאף אחד לא יצטרך להקליד
#    דבר: לחיצה כפולה, והגשר מוצא לבד את האירוע שרץ.
FROZEN = bool(getattr(sys, "frozen", False))
BUNDLE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
if FROZEN:
    DEFAULT_DLL = os.path.join(BUNDLE, "dll")

# ⚠️ הכתובת והמפתח **אינם בקוד**. הם נכתבים ל-_build_cfg.py
#    בזמן הבנייה ונצרבים לתוך ה-exe. מפתח שנכנס פעם אחת
#    לריפו נשאר בהיסטוריה גם אחרי מחיקה.
#    בהרצה מהמקור אין קובץ כזה — מעבירים --base ו---key ידנית.
try:
    from _build_cfg import BASE as _B, KEY as _K
    DEFAULT_BASE, DEFAULT_KEY = _B, _K
except Exception:
    pass


def hold():
    """מחזיק את החלון. בלי זה כל שגיאה נעלמת עם החלון."""
    try:
        input("\nלסגירה — Enter.")
    except Exception:
        pass

DEVICE_TYPES = [(3, "RF219"), (1, "RF217"), (2, "RF218"), (4, "RF215")]
MT_STUDENT = 2

NOTES = {
    "unmapped": "השלט אינו משויך לתלמיד",
    "idle": "אין שאלה פתוחה",
    "not_open": "השאלה על המסך — השעון עוד לא נפתח",
    "not_in_tiebreak": "שובר שוויון — השלט הזה אינו משתתף",
    "not_his_turn": "השאלה מופנית לילד אחר",
    "not_player": "אינו ברשימת המשתתפים בגמר",
    "eliminated": "הודח בסבב קודם",
    "multi": "בחירה מרובה — לא נספרת",
    "range": "מקש מחוץ לטווח התשובות",
    "late": "אחרי הזמן",
    "dup": "כבר ענה על השאלה הזו",
    "other_class": "תלמיד מכיתה אחרת",
    "closed": "הסבב נסגר",
    "registered": "נרשם",
}


def load_dll(folder):
    path = os.path.join(folder, "rf21x-api.dll")
    if not os.path.exists(path):
        sys.exit("לא נמצא rf21x-api.dll בנתיב:\n  %s\n"
                 "התקן את Trix Receiver או העבר --dll" % folder)
    os.chdir(folder)              # msvcr100/msvcp100 יושבים לידו
    os.add_dll_directory(folder)
    d = ctypes.CDLL(path)

    d.rf21x_createDevice.argtypes = [ctypes.c_int]
    d.rf21x_createDevice.restype = ctypes.c_void_p
    d.rf21x_open.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_int]
    d.rf21x_open.restype = ctypes.c_int
    d.rf21x_createMessageBuffer.restype = ctypes.c_void_p
    d.rf21x_startQuiz.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
                                  ctypes.c_int, ctypes.c_int]
    d.rf21x_startQuiz.restype = ctypes.c_int
    d.rf21x_getMessage.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    d.rf21x_getMessage.restype = ctypes.c_int
    for fn in ("rf21x_getMessageType", "rf21x_getKeypadId", "rf21x_getQuizType"):
        getattr(d, fn).argtypes = [ctypes.c_void_p]
        getattr(d, fn).restype = ctypes.c_int
    d.rf21x_getData.argtypes = [ctypes.c_void_p]
    d.rf21x_getData.restype = ctypes.c_char_p
    d.rf21x_getHidSerialNumber.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
    d.rf21x_getHidSerialNumber.restype = ctypes.c_int
    for fn in ("rf21x_stopQuiz", "rf21x_close", "rf21x_destoryDevice",
               "rf21x_destoryMessageBuffer"):
        getattr(d, fn).argtypes = [ctypes.c_void_p]
    return d


def trix_running():
    try:
        import subprocess
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Trix Receiver.exe"],
                             capture_output=True, text=True, timeout=10).stdout
        return "Trix Receiver.exe" in out
    except Exception:
        return False


def api(base, path, params, timeout=8, post=False):
    url = base.rstrip("/") + path + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, method="POST" if post else "GET",
                                 data=b"" if post else None,
                                 headers={"user-agent": "trix-bridge/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def main():
    ap = argparse.ArgumentParser(description="גשר השלטים לטריוויה")
    # ⚠️ לא required: את העברית מבקשים כאן ולא ב-cmd. קובץ cmd נקרא
    #    בקידוד העברי של חלונות, וטקסט UTF-8 בתוכו מתפרק לשורות
    #    "is not recognized as an internal or external command".
    ap.add_argument("--id", default="", help="טוקן סבב הכיתה (16 ספרות הקס)")
    ap.add_argument("--base", default=DEFAULT_BASE, help="כתובת המערכת")
    ap.add_argument("--key", default=DEFAULT_KEY,
                    help="מפתח הגשר — מאתר את הסבב הפעיל לבד")
    ap.add_argument("--dll", default=DEFAULT_DLL, help="תיקיית rf21x-api.dll")
    ap.add_argument("--quiz-type", type=int, default=0,
                    help="ברירת המחדל נקראת מההגדרות שבאתר")
    ap.add_argument("--min-id", type=int, default=1)
    ap.add_argument("--max-id", type=int, default=2000)
    a = ap.parse_args()

    print("גשר השלטים — טריוויה")
    print("─" * 52)

    # ⚠️ Trix Receiver נסגרת כאן ולא ב-cmd: היא עולה לבד ברקע, והיא
    #    גונבת את המקלט בשקט — כל לחיצה נמסרת פעם אחת בלבד למי שדגם
    #    אותה ראשון, בלי שום הודעת שגיאה בצד שלנו.
    if trix_running():
        print("Trix Receiver פתוחה — סוגר אותה כדי לשחרר את המקלט…")
        try:
            import subprocess
            subprocess.run(["taskkill", "/F", "/IM", "Trix Receiver.exe"],
                           capture_output=True, timeout=10)
            time.sleep(2)
        except Exception:
            print("⚠️  הסגירה נכשלה. סגור אותה ידנית ונסה שוב.")
        print()

    # עם מפתח אין מה להקליד: השרת אומר מה רץ עכשיו.
    if a.key and not a.id.strip():
        try:
            r = api(a.base, "/api/clicker/active", {"key": a.key})
            a.id = r.get("id") or ""
        except Exception as e:
            print("לא הצלחתי לאתר את הסבב הפעיל (%s)" % e)
        if not a.id:
            print("אין כרגע סבב פעיל. פתח את האירוע בדף הניהול,")
            print("והגשר יתפוס אותו לבד תוך חצי דקה.")
            print()

    # אם גם זה לא הצליח — מקלידים ידנית. ⚠️ לא ב-cmd: ראה ההערה
    # ליד ap.add_argument.
    while not a.id.strip():
        print("הדבק את מזהה הסבב — 16 התווים בכתובת הקונסולה אחרי id=")
        print("  …/console?id=XXXXXXXXXXXXXXXX")
        try:
            a.id = input("מזהה: ").strip()
        except (EOFError, KeyboardInterrupt):
            sys.exit("\nבוטל.")
        print()

    # קודם השרת: אין טעם לפתוח חומרה אם הטוקן שגוי או שאין רשת
    try:
        st = api(a.base, "/api/clicker/state", {"id": a.id})
    except urllib.error.HTTPError as e:
        sys.exit("השרת החזיר %s — בדוק את הטוקן ואת הכתובת" % e.code)
    except Exception as e:
        sys.exit("אין חיבור לשרת (%s): %s" % (a.base, e))
    if st.get("error"):
        sys.exit("השרת: %s" % st["error"])
    print("סבב: %s%s" % (st.get("title") or "חידון כיתה",
                         ("  ·  כיתה " + st["cls"]) if st.get("cls") else ""))

    d = load_dll(a.dll)
    buf = ctypes.create_string_buffer(256)
    if d.rf21x_getHidSerialNumber(0, buf, 256) > 0:
        print("מקלט: %s" % buf.value.decode("ascii", "replace"))
    else:
        print("⚠️  המקלט אינו מזוהה — בדוק שהוא מחובר ל-USB")

    dev = None
    for t, name in DEVICE_TYPES:
        cand = d.rf21x_createDevice(t)
        if cand and d.rf21x_open(cand, b"hid://", a.min_id, a.max_id):
            dev, model = cand, name
            break
        if cand:
            d.rf21x_destoryDevice(cand)
    if not dev:
        sys.exit("לא ניתן לפתוח את המקלט. סגור את Trix Receiver ונסה שוב.")
    print("דגם: %s" % model)

    msg = d.rf21x_createMessageBuffer()
    # סוג הסבב מגיע מההגדרות שבאתר, אלא אם נמסר במפורש בשורת הפקודה
    quiz_type = a.quiz_type or int(st.get("quiz_type") or 3)
    if not d.rf21x_startQuiz(dev, quiz_type, -1, -1, 1):
        sys.exit("פתיחת הסבב במקלט נכשלה")
    print("מאזין ללחיצות (סוג סבב %d).  Ctrl+C לעצירה." % quiz_type)
    print("─" * 52)

    sent = ok = 0
    beat = 0.0
    try:
        while True:
            # דפיקת לב לקונסולה כל עשר שניות. בלעדיה אין דרך להבדיל
            # בין גשר שנפל לבין ילד שפשוט לא לחץ, והמנחה מגלה את זה
            # רק כשהאולם כבר לוחץ ושום דבר לא קורה.
            now = time.time()
            if now - beat >= 10:
                beat = now
                try:
                    api(a.base, "/api/clicker/ctl/ping", {"id": a.id},
                        timeout=5, post=True)
                except Exception:
                    pass
                # ⚠️ ומעקב אחרי הסבב הפעיל: בין גמר ב-ד לגמר ה-ח
                #    נפתח סבב חדש עם טוקן אחר, ובלי זה הלחיצות היו
                #    ממשיכות להירשם לאירוע שכבר הסתיים.
                if a.key:
                    try:
                        r = api(a.base, "/api/clicker/active", {"key": a.key},
                                timeout=5)
                        new = r.get("id") or ""
                        if new and new != a.id:
                            a.id = new
                            print("─" * 52)
                            print("עברתי לסבב חדש: %s" % (r.get("title") or new))
                            print("─" * 52)
                    except Exception:
                        pass
            if not d.rf21x_getMessage(dev, msg):
                time.sleep(0.03)
                continue
            if d.rf21x_getMessageType(msg) != MT_STUDENT:
                continue
            keypad = d.rf21x_getKeypadId(msg)
            raw = d.rf21x_getData(msg)
            data = (raw or b"").decode("ascii", "replace").strip().upper()
            if not data:
                continue
            sent += 1
            try:
                r = api(a.base, "/api/clicker/press",
                        {"id": a.id, "keypad": keypad, "data": data}, post=True)
            except Exception as e:
                print("שלט %-4d %-4s ✗ שגיאת רשת: %s" % (keypad, data, e))
                continue
            if r.get("registered"):
                print("שלט %-4d → נרשם ל%s" % (keypad, r["registered"]["name"]))
                continue
            if r.get("counted"):
                ok += 1
                print("שלט %-4d %-4s ✓ %s" % (keypad, data, r.get("name") or ""))
            else:
                print("שלט %-4d %-4s · %s%s" % (
                    keypad, data, NOTES.get(r.get("note"), r.get("note") or "לא נספר"),
                    ("  (%s)" % r["name"]) if r.get("name") else ""))
    except KeyboardInterrupt:
        print()
    finally:
        print("─" * 52)
        print("נקלטו %d לחיצות, מהן %d נספרו." % (sent, ok))
        d.rf21x_stopQuiz(dev)
        d.rf21x_close(dev)
        d.rf21x_destoryMessageBuffer(msg)
        d.rf21x_destoryDevice(dev)


if __name__ == "__main__":
    # ⚠️ ב-exe אין מי שיריץ pause. כל יציאה — רגילה, שגיאת
    #    sys.exit עם הודעה, או חריגה — חייבת להשאיר את ההודעה
    #    על המסך, אחרת מי שבאולם רואה חלון שנפתח ונסגר.
    try:
        main()
    except SystemExit as e:
        if e.code not in (0, None):
            print()
            print(e.code)
        if FROZEN:
            hold()
        raise SystemExit(0)
    except Exception:
        import traceback
        traceback.print_exc()
        if FROZEN:
            hold()
        raise SystemExit(1)
    if FROZEN:
        hold()
