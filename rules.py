"""Rule-based checks (ordinary programming, not AI). No screen code here."""
import re
from calendar import monthrange
from datetime import date, datetime

BATCH_PATTERN = r"[A-Z0-9-]{4,15}"   # demo format, change to match your own

def parse_date(text, end_of_month=False):
    """Accept DD/MM/YYYY or MM/YYYY. Return a date, or None if invalid."""
    text = (text or "").strip().replace("-", "/").replace(".", "/")
    try:
        if text.count("/") == 2:
            return datetime.strptime(text, "%d/%m/%Y").date()
        d = datetime.strptime(text, "%m/%Y").date()
        # Prototype convention: MFG = first day, EXP = last day of the month
        return d.replace(day=monthrange(d.year, d.month)[1]) if end_of_month else d
    except ValueError:
        return None

def check_batch(batch_no, mfg_text, exp_text):
    issues = []
    for label, value in [("Batch number", batch_no), ("Manufacturing date", mfg_text),
                         ("Expiry date", exp_text)]:
        if not (value or "").strip():
            issues.append(("R01", f"{label} is missing"))
    if batch_no and not re.fullmatch(BATCH_PATTERN, batch_no):
        issues.append(("R05", "Batch number must be 4-15 letters, digits or hyphens"))
    mfg, exp = parse_date(mfg_text), parse_date(exp_text, True)
    if mfg_text and not mfg:
        issues.append(("R05", "Manufacturing date is not a valid DD/MM/YYYY or MM/YYYY date"))
    if exp_text and not exp:
        issues.append(("R05", "Expiry date is not a valid DD/MM/YYYY or MM/YYYY date"))
    if mfg and mfg > date.today():
        issues.append(("R02", "Manufacturing date is in the future"))
    if mfg and exp and exp <= mfg:
        issues.append(("R02", "Expiry date is not after manufacturing date"))
    if exp and exp < date.today():
        issues.append(("R07", "Batch has expired"))
    return issues

def lookalike(batch_no):
    """Make O/0, I/1 and hyphen differences look the same."""
    return batch_no.upper().replace("O", "0").replace("I", "1").replace("-", "")

def similar_batches(batch_no, existing):
    return [b for b in existing if b != batch_no and lookalike(b) == lookalike(batch_no)]

def parse_label(text):
    """Pick the four fields out of raw OCR text."""
    def find(pattern):
        m = re.search(pattern, text, re.I | re.M)
        return m.group(1).strip() if m else ""
    dates = r"((?:\d{1,2}[/.-])?\d{1,2}[/.-]\d{4})"
    return {
        "product": find(r"^\s*product(?:\s*name)?\s*[:\-]\s*(.+)$"),
        "batch_no": find(r"(?:batch|b\.?\s*no|lot)(?:\s*(?:no|number))?\.?\s*[:\-]?\s*([A-Z0-9-]{4,15})").upper(),
        "mfg": find(r"(?:mfg|mfd|manufactur\w*)\.?(?:\s*date)?\s*[:\-]?\s*" + dates),
        "exp": find(r"(?:exp|expiry)\.?(?:\s*date)?\s*[:\-]?\s*" + dates),
    }

def compare_label(label, record):
    """label: corrected OCR fields. record: the registered batch."""
    issues = []
    clean = lambda s: " ".join(str(s).lower().split())
    if not all(label.values()):
        issues.append(("R01", "One or more label fields are blank"))
    if label["product"] and clean(label["product"]) != clean(record["product"]):
        issues.append(("R04", f"Product differs: label '{label['product']}', record '{record['product']}'"))
    if label["batch_no"] and label["batch_no"].upper() != record["batch_no"]:
        issues.append(("R03", f"Batch differs: label '{label['batch_no']}', record '{record['batch_no']}'"))
    for key, column, name, end in [("mfg", "mfg_date", "Manufacturing", False),
                                   ("exp", "exp_date", "Expiry", True)]:
        if label[key] and parse_date(label[key], end) != parse_date(record[column], end):
            issues.append(("R04", f"{name} date differs: label {label[key]}, record {record[column]}"))
    return issues

def evaluate(value, unit, crit):
    """Pass, Fail or Review. Limits are inclusive and come from the user's specification."""
    if crit is None or unit != crit["unit"]:
        return "Review"
    low, high = crit["min_value"], crit["max_value"]
    if low == low and low is not None and value < low:    # x == x is False for blank (NaN)
        return "Fail"
    if high == high and high is not None and value > high:
        return "Fail"
    return "Pass"
