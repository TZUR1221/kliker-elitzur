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
import io
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

# ⚠ במצב חלון (--noconsole) אין stdout בכלל, ו-print מפיל את
#   התוכנה לפני שהחלון נפתח.
class _Null:
    def write(self, *a):
        return 0
    def flush(self):
        pass
    def reconfigure(self, **k):
        pass

if sys.stdout is None:
    sys.stdout = _Null()
if sys.stderr is None:
    sys.stderr = _Null()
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


# ───────────────────────── לוג ─────────────────────────
# ⚠️ נכתב לתיקיית המשתמש ולא ליד ה-exe: ה-exe עשוי לשבת על
#    שולחן העבודה, בכונן רשת או בתיקייה מוגנת שאין בה הרשאת
#    כתיבה — ואז הלוג עצמו נכשל בדיוק כשצריך אותו.
LOG_DIR = os.path.join(os.environ.get("LOCALAPPDATA")
                       or os.path.expanduser("~"), "KlikerElitzur")
LOG_PATH = None
LOG_WHY = u""      # למה אין לוג — ולא ניחוש
_log_fh = None

# ───── גשר אל החלון הגרפי ─────
# UI = פונקציה שמקבלת שורה. None = מצב שורת פקודה.
# ⚠️ STATE הוא מה שהחלון מצייר. הלוגיקה לא יודעת על tkinter
#    ולא מייבאת אותו — כך אפשר להריץ את הגשר גם בלי חלון.
UI = None
NO_INPUT = False
STATE = {"round": "", "device": "", "live": False,
         "sent": 0, "ok": 0, "fail": "",
         # ⚠️ הכתובות של המסכים. הגשר כבר יודע את הטוקן, ולכן
         #    אין שום סיבה שמישהו יעתיק קישור ביד — ובמיוחד לא
         #    בחיבור מרוחק, שבו העתקה בין המחשבים אינה עובדת.
         "console": "", "screen": ""}


def log_open():
    global LOG_PATH, LOG_WHY, _log_fh
    try:
        if not os.path.isdir(LOG_DIR):
            os.makedirs(LOG_DIR)
        LOG_PATH = os.path.join(LOG_DIR, time.strftime("bridge-%Y%m%d.log"))
        _log_fh = io.open(LOG_PATH, "a", encoding="utf-8", errors="replace")
        _log_fh.write(u"\n" + u"=" * 60 + u"\n")
    except Exception as e:
        # ⚠️ לא except סתום. כשהלוג עצמו נכשל, הסיבה היא הדבר
        #    היחיד שיש — וההודעה "אין הרשאה" הייתה ניחוש שגוי.
        LOG_PATH = None            # בלי לוג עדיין רצים; לא נופלים בגללו
        _log_fh = None
        LOG_WHY = u"%s: %s" % (type(e).__name__, e)


def log(msg, show=True):
    """שורה אחת ללוג, וברירת המחדל גם למסך."""
    line = u"%s  %s" % (time.strftime("%H:%M:%S"), msg)
    if show:
        if UI:
            try:
                UI(msg)
            except Exception:
                pass
        else:
            print(msg)
    if _log_fh:
        try:
            _log_fh.write(line + u"\n")
            _log_fh.flush()
        except Exception:
            pass


def log_only(msg):
    log(msg, show=False)


def explain(e):
    """
    תרגום שגיאה לסיבה סבירה ולפעולה. זה ההבדל בין
    "HTTPError 403" לבין "הסינון חוסם את הכתובת".
    """
    import socket
    import ssl
    txt = u"%s: %s" % (type(e).__name__, e)
    if isinstance(e, urllib.error.HTTPError):
        if e.code == 418:
            return txt, u"הסינון (נטפרי) חוסם את הכתובת. יש לבקש אישור לאתר."
        if e.code == 403:
            return txt, u"השרת דחה את המפתח. ודא שהגרסה עדכנית."
        if e.code == 404:
            return txt, u"אין כרגע סבב פעיל, או שהטוקן שגוי."
        if 500 <= e.code < 600:
            return txt, u"תקלה זמנית בשרת. נסה שוב בעוד דקה."
        return txt, u"השרת החזיר שגיאה %d." % e.code
    if isinstance(e, ssl.SSLError):
        return txt, u"תקלת אבטחה בחיבור — לרוב הסינון חותם מחדש את התעודה."
    if isinstance(e, (socket.timeout, TimeoutError)):
        return txt, u"השרת לא ענה בזמן. בדוק חיבור אינטרנט."
    if isinstance(e, urllib.error.URLError):
        return txt, u"אין חיבור לאינטרנט, או שהכתובת חסומה."
    if isinstance(e, OSError) and getattr(e, "winerror", None) == 126:
        return txt, u"ספריית המקלט לא נטענה. ייתכן שאנטי-וירוס מחק חלק מהקובץ."
    return txt, u""


def diag(base):
    """
    בדיקה עצמית בפתיחה. כל שורה כאן היא תקלה שכבר קרתה למישהו.
    """
    import platform
    import socket
    log(u"גרסה 1.1  ·  %s  ·  %s"
        % (platform.platform(), platform.architecture()[0]))
    if LOG_PATH:
        log(u"לוג: %s" % LOG_PATH)
    else:
        log(u"\u26a0  לא ניתן לכתוב לוג ל-%s" % LOG_DIR)
        if LOG_WHY:
            log(u"    הסיבה: %s" % LOG_WHY)
    if FROZEN and not os.path.isdir(os.path.join(BUNDLE, "dll")):
        log(u"\u26a0  ספריות המקלט חסרות מהחבילה — ייתכן שאנטי-וירוס "
            u"מחק אותן. הוצא את הקובץ מההסגר והרץ שוב.")
    try:
        socket.gethostbyname(urllib.parse.urlparse(base).hostname)
        log_only(u"DNS תקין עבור %s" % base)
    except Exception as e:
        txt, hint = explain(e)
        log(u"\u26a0  שם האתר אינו נפתר. %s" % (hint or txt))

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


def as_num(data):
    """A→1, B→2… מה שהמנחה חושב עליו הוא מספר התשובה."""
    if not data:
        return "?"
    c = data[0]
    i = "ABCDEFGHIJ".find(c)
    return str(i + 1) if i >= 0 else data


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
                                 headers={"user-agent": "trix-bridge/1.1"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read().decode("utf-8")
        log_only(u"%s %s -> %s" % ("POST" if post else "GET", path, body[:300]))
        return json.loads(body)
    except Exception as e:
        txt, hint = explain(e)
        log_only(u"%s %s נכשל — %s %s" % ("POST" if post else "GET",
                                          path, txt, hint))
        raise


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

    log_open()
    print("גשר השלטים — טריוויה")
    print("─" * 52)
    log_only(u"שורת הפקודה: %s" % " ".join(sys.argv[1:]))
    diag(a.base)
    print("─" * 52)

    # ⚠️ Trix Receiver נסגרת כאן ולא ב-cmd: היא עולה לבד ברקע, והיא
    #    גונבת את המקלט בשקט — כל לחיצה נמסרת פעם אחת בלבד למי שדגם
    #    אותה ראשון, בלי שום הודעת שגיאה בצד שלנו.
    if trix_running():
        log("Trix Receiver פתוחה — סוגר אותה כדי לשחרר את המקלט…")
        try:
            import subprocess
            subprocess.run(["taskkill", "/F", "/IM", "Trix Receiver.exe"],
                           capture_output=True, timeout=10)
            time.sleep(2)
        except Exception:
            log("⚠️  הסגירה נכשלה. סגור אותה ידנית ונסה שוב.")
        print()

    # עם מפתח אין מה להקליד: השרת אומר מה רץ עכשיו.
    if a.key and not a.id.strip():
        try:
            r = api(a.base, "/api/clicker/active", {"key": a.key})
            a.id = r.get("id") or ""
        except Exception as e:
            log("לא הצלחתי לאתר את הסבב הפעיל (%s)" % e)
        if not a.id:
            log("אין כרגע סבב פעיל. פתח את האירוע בדף הניהול,")
            print("והגשר יתפוס אותו לבד תוך חצי דקה.")
            print()

    # אם גם זה לא הצליח — מקלידים ידנית. ⚠️ לא ב-cmd: ראה ההערה
    # ליד ap.add_argument.
    # ⚠️ בחלון גרפי אין מי שיקליד, ו-input() היה תולה את החוט
    #    לנצח בלי שאיש יידע למה.
    if NO_INPUT and not a.id.strip():
        sys.exit("אין כרגע סבב פעיל. פתח את קונסולת המנחה — "
                 "הגשר יתפוס אותו לבד תוך עשר שניות.")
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
    STATE["round"] = st.get("title") or "חידון כיתה"
    STATE["console"] = "%s/console?id=%s" % (a.base.rstrip("/"), a.id)
    if st.get("view"):
        STATE["screen"] = "%s/screen?v=%s" % (a.base.rstrip("/"), st["view"])
    log("סבב: %s%s" % (st.get("title") or "חידון כיתה",
                         ("  ·  כיתה " + st["cls"]) if st.get("cls") else ""))

    d = load_dll(a.dll)
    buf = ctypes.create_string_buffer(256)
    if d.rf21x_getHidSerialNumber(0, buf, 256) > 0:
        log("מקלט: %s" % buf.value.decode("ascii", "replace"))
    else:
        log("⚠️  המקלט אינו מזוהה. בדוק שהדונגל מחובר לשקע.")

    dev = None
    for t, name in DEVICE_TYPES:
        cand = d.rf21x_createDevice(t)
        if cand and d.rf21x_open(cand, b"hid://", a.min_id, a.max_id):
            dev, model = cand, name
            break
        if cand:
            d.rf21x_destoryDevice(cand)
    if not dev:
        sys.exit("לא ניתן לפתוח את המקלט. ייתכן שתוכנת הקליטה "
                 "של היצרן פתוחה ברקע — סגור אותה ונסה שוב.")
    STATE["device"] = model
    log_only("דגם: %s" % model)

    msg = d.rf21x_createMessageBuffer()
    # סוג הסבב מגיע מההגדרות שבאתר, אלא אם נמסר במפורש בשורת הפקודה
    quiz_type = a.quiz_type or int(st.get("quiz_type") or 3)
    if not d.rf21x_startQuiz(dev, quiz_type, -1, -1, 1):
        sys.exit("פתיחת הסבב במקלט נכשלה")
    STATE["live"] = True
    STATE["fail"] = ""
    log("מאזין ללחיצות.")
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
                            STATE["round"] = r.get("title") or new
                            STATE["console"] = "%s/console?id=%s" % (
                                a.base.rstrip("/"), new)
                            try:
                                st2 = api(a.base, "/api/clicker/state",
                                          {"id": new}, timeout=5)
                                if st2.get("view"):
                                    STATE["screen"] = "%s/screen?v=%s" % (
                                        a.base.rstrip("/"), st2["view"])
                            except Exception:
                                pass
                            log("עברתי לסבב חדש: %s" % (r.get("title") or new))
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
            STATE["sent"] = sent
            try:
                r = api(a.base, "/api/clicker/press",
                        {"id": a.id, "keypad": keypad, "data": data}, post=True)
            except Exception as e:
                _t, _h = explain(e)
                log_only("שלט %d %s — %s" % (keypad, data, _t))
                log("✗  שלט %d  ·  %s" % (keypad, _h or "שגיאת רשת"))
                continue
            if r.get("registered"):
                log("נרשם:  %s  ·  שלט %d"
                    % (r["registered"]["name"], keypad))
                continue
            if r.get("counted"):
                ok += 1
                STATE["ok"] = ok
                log("✓  %s  ·  לחץ %s  ·  שלט %d"
                    % (r.get("name") or "—", as_num(data), keypad))
            else:
                log("·  %s  ·  לחץ %s  ·  %s"
                    % (r.get("name") or ("שלט %d" % keypad), as_num(data),
                       NOTES.get(r.get("note"), r.get("note") or "לא נספר")))
    except KeyboardInterrupt:
        print()
    finally:
        print("─" * 52)
        log("נקלטו %d לחיצות, מהן %d נספרו." % (sent, ok))
        d.rf21x_stopQuiz(dev)
        d.rf21x_close(dev)
        d.rf21x_destoryMessageBuffer(msg)
        d.rf21x_destoryDevice(dev)


HELP = u"""
\u05ea\u05e7\u05dc\u05d5\u05ea \u05e0\u05e4\u05d5\u05e6\u05d5\u05ea
\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500
  המקלט אינו מזוהה        הדונגל אינו מחובר, או שהשקע אינו עובד.
                          נסה שקע USB אחר, ישירות במחשב ולא במפצל.
  לא ניתן לפתוח את המקלט  Trix Receiver עלתה שוב ברקע. סגור אותה
                          במנהל המשימות והרץ שוב.
  אין כרגע סבב פעיל       האירוע לא נפתח עדיין, או שקונסולת המנחה
                          לא נטענה. פתח אותה — הגשר יתפוס תוך 10 שניות.
  הסינון חוסם             נטפרי. צריך לאשר את mosadnet.com.
  הקובץ נעלם אחרי הורדה   אנטי-וירוס. הוצא מההסגר ואשר את הקובץ.
  חלונות מזהיר בהפעלה     SmartScreen. "מידע נוסף" ואז "הפעל בכל זאת".
  לחיצות נדחות            אינה תקלה בגשר — הסיבה מודפסת ליד כל לחיצה.
"""


if __name__ == "__main__":
    # ⚠️ החלון הוא ברירת המחדל. --console מחזיר את המצב הישן,
    #    והוא גם מה שרץ אם tkinter חסר מסיבה כלשהי.
    if "--console" not in sys.argv:
        try:
            log_open()
            import ui
            ui.run(sys.modules[__name__])
            raise SystemExit(0)
        except ImportError:
            pass
    # ⚠️ ב-exe אין מי שיריץ pause. כל יציאה — רגילה, שגיאת
    #    sys.exit עם הודעה, או חריגה — חייבת להשאיר את ההודעה
    #    על המסך, אחרת מי שבאולם רואה חלון שנפתח ונסגר.
    code = 0
    try:
        main()
    except SystemExit as e:
        if e.code not in (0, None):
            print()
            print(e.code)
            log_only(u"יציאה: %s" % e.code)
            print(HELP)
            code = 1
    except KeyboardInterrupt:
        pass
    except Exception:
        import traceback
        tb = traceback.format_exc()
        print()
        print(u"\u2717 תקלה לא צפויה.")
        log_only(tb)
        print(tb.strip().splitlines()[-1] if tb.strip() else u"")
        print(HELP)
        code = 1
    if LOG_PATH:
        print(u"\nהלוג המלא: %s" % LOG_PATH)
        print(u"אפשר לשלוח את הקובץ הזה כדי שנראה מה קרה.")
    if FROZEN:
        hold()
    raise SystemExit(code)
