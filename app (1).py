import hashlib, sqlite3, uuid
from pathlib import Path
import plotly.express as px
import pytesseract
import streamlit as st
from PIL import Image, ImageDraw, ImageFont, ImageOps
import database as db
import rules

st.set_page_config(page_title="PharmaVerify", page_icon="💊", layout="wide")
db.init()
TESSERACT = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
if TESSERACT.exists():
    pytesseract.pytesseract.tesseract_cmd = str(TESSERACT)

def show_issues(issues):
    if not issues:
        st.success("No issues found by these software checks.")
    for code, reason in issues:
        st.error(f"{code}: {reason}")

def pick_batch():
    df = db.batches()
    if df.empty:
        st.info("Register a batch first.")
        st.stop()
    names = {
        row["id"]: f"{row['batch_no']} | {row['product']}" for _, row in df.iterrows()}
    bid = st.selectbox("Batch", list(names), format_func=names.get)
    return int(bid), df[df.id == bid].iloc[0]

def dashboard():
    st.title("Quality overview")
    batches = db.batches()
    checks = db.table("""SELECT 'Inspection' AS kind, result, date(created_at) AS day FROM inspections
                         UNION ALL SELECT test_type, result, date(created_at) FROM tests""")
    inspections = db.table("SELECT * FROM inspections")
    issues = db.table("SELECT code, reason, batch_id, created_at FROM issues ORDER BY id DESC")
    cols = st.columns(5)
    cols[0].metric("Batches", len(batches))
    cols[1].metric("Inspections", len(inspections))
    for col, name, result in zip(cols[2:], ["Passed", "Failed", "Review"], ["Pass", "Fail", "Review"]):
        col.metric(name, int((checks.result == result).sum()))
    st.caption(f"Batches with open issues: {issues.batch_id.nunique()}")
    if not checks.empty:
        colours = {"Pass": "#0B6E69", "Fail": "#B42318", "Review": "#C77700"}
        counts = checks.groupby(["kind", "result"]).size().reset_index(name="count")
        st.plotly_chart(px.bar(counts, x="kind", y="count", color="result",
                               color_discrete_map=colours, title="Results by check type"))
        daily = checks.groupby("day").size().reset_index(name="checks")
        st.plotly_chart(px.line(daily, x="day", y="checks", markers=True, title="Checks per day"))
    st.subheader("Open issues")
    st.dataframe(issues, hide_index=True)

def register():
    st.title("Register product and batch")
    with st.form("product", clear_on_submit=False):
        st.subheader("Product (use fictional data)")
        code = st.text_input("Product code").strip().upper()
        name = st.text_input("Product name").strip()
        strength = st.text_input("Strength (optional)")
        form = st.selectbox("Dosage form", ["Tablet", "Capsule", "Syrup", "Other"])
        if st.form_submit_button("Save product"):
            if not code or not name:
                st.error("Product code and name are required.")
            else:
                try:
                    db.run("INSERT INTO products(code,name,strength,dosage_form) VALUES(?,?,?,?)",
                           (code, name, strength, form))
                    st.success("Product saved.")
                except sqlite3.IntegrityError:
                    st.error("That product code already exists.")
    products = db.table("SELECT * FROM products")
    if products.empty:
        return
    names = dict(zip(products.id.tolist(), products.code + " | " + products.name))
    with st.form("batch"):
        st.subheader("Batch")
        pid = st.selectbox("Product", list(names), format_func=names.get)
        batch_no = st.text_input("Batch number").strip().upper()
        mfg = st.text_input("Manufacturing date (DD/MM/YYYY or MM/YYYY)").strip()
        exp = st.text_input("Expiry date (DD/MM/YYYY or MM/YYYY)").strip()
        if st.form_submit_button("Save batch"):
            issues = rules.check_batch(batch_no, mfg, exp)
            similar = rules.similar_batches(batch_no, db.batches().batch_no.tolist())
            if any(c != "R07" for c, _ in issues):
                show_issues(issues)
                return
            issues += [("R06", f"Possible duplicate of {b}") for b in similar]
            try:
                bid = db.run("INSERT INTO batches(product_id,batch_no,mfg_date,exp_date) VALUES(?,?,?,?)",
                             (pid, batch_no, mfg, exp))
                db.save_issues(bid, "record", issues)
                st.success("Batch saved.")
                if issues:
                    show_issues(issues)
            except sqlite3.IntegrityError:
                st.error("R06: this batch is already registered for this product.")

def verify():
    st.title("Verify a batch")
    bid, rec = pick_batch()
    st.dataframe(rec.to_frame("value").astype(str))
    issues = rules.check_batch(rec.batch_no, rec.mfg_date, rec.exp_date)
    issues += [("R06", f"Possible duplicate of {b}")
               for b in rules.similar_batches(rec.batch_no, db.batches().batch_no.tolist())]
    show_issues(issues)
    if st.button("Save verification result"):
        db.save_issues(bid, "record", issues)
        st.success("Saved.")

def sample_label(rec):
    img = Image.new("RGB", (900, 360), "white")
    text = (f"Product: {rec['product']}\nBatch No: {rec.batch_no}\n"
            f"MFG: {rec.mfg_date}\nEXP: {rec.exp_date}\nFICTIONAL SAMPLE")
    ImageDraw.Draw(img).multiline_text((40, 30), text, fill="black",
                                       font=ImageFont.load_default(size=40), spacing=18)
    return img

def ocr_scan():
    st.title("Scan a label")
    bid, rec = pick_batch()
    upload = st.file_uploader("Label image", type=["png", "jpg", "jpeg"])
    demo = st.checkbox("Use a generated sample label")
    if not upload and not demo:
        return
    try:
        img = ImageOps.exif_transpose(Image.open(upload)) if upload else sample_label(rec)
        st.image(img)
        grey = ImageOps.grayscale(img)
        if grey.width < 1500:
            grey = grey.resize((grey.width * 2, grey.height * 2))
        text = pytesseract.image_to_string(grey)
    except pytesseract.TesseractNotFoundError:
        st.error("Tesseract is not installed. See README.md.")
        return
    except OSError:
        st.error("This file is not a readable image.")
        return
    with st.expander("Raw OCR text"):
        st.text(text)
    found = rules.parse_label(text)
    key = f"{bid}-{hashlib.md5(text.encode()).hexdigest()}"   # new scan, new boxes
    st.subheader("Review and correct")
    label = {field: st.text_input(title, found[field], key=f"{field}-{key}").strip()
             for field, title in [("product", "Product"), ("batch_no", "Batch number"),
                                  ("mfg", "Manufacturing date"), ("exp", "Expiry date")]}
    if st.button("Compare with record"):
        issues = rules.compare_label(label, rec)
        db.save_issues(bid, "label", issues)
        show_issues(issues)

def inspection():
    st.title("Packaging inspection")
    bid, _ = pick_batch()
    level = st.radio("Level", ["Primary", "Secondary"], horizontal=True)
    checks = {"Primary": ["Seal intact", "No cracks or leaks", "Print legible"],
              "Secondary": ["Carton undamaged", "Label matches", "Leaflet present"]}[level]
    with st.form("inspect", clear_on_submit=True):
        inspector = st.text_input("Inspector name").strip()
        ticked = [st.checkbox(c, key=f"{level}-{c}") for c in checks]
        defect = st.selectbox("Visual defect or damage", ["None", "Crack", "Leak", "Dent",
                              "Tear", "Poor print", "Missing item", "Other"])
        severity = st.selectbox("Severity", ["-", "Minor", "Major", "Critical"])
        notes = st.text_area("Notes")
        photo = st.file_uploader("Photo (optional)", type=["png", "jpg", "jpeg"])
        result = st.selectbox("Result", ["Review", "Pass", "Fail"])
        if st.form_submit_button("Save inspection"):
            if not inspector:
                st.error("Inspector name is required.")
            else:
                if result == "Pass" and (defect != "None" or not all(ticked)):
                    result = "Review"
                    st.warning("Changed to Review: a check is unticked or a defect is recorded.")
                path = ""
                try:
                    if photo:
                        (db.DATA / "photos").mkdir(exist_ok=True)
                        path = str(db.DATA / "photos" / f"{uuid.uuid4().hex}.jpg")
                        Image.open(photo).convert("RGB").save(path)
                    db.run("""INSERT INTO inspections(batch_id,level,inspector,result,defect,
                              severity,notes,photo) VALUES(?,?,?,?,?,?,?,?)""",
                           (bid, level, inspector, result, defect, severity, notes, path))
                    st.success(f"Saved as {result}.")
                except OSError:
                    st.error("The photo could not be read. Nothing was saved.")
    st.subheader("History")
    st.dataframe(db.table("""SELECT created_at, level, inspector, result, defect, severity, notes
                             FROM inspections WHERE batch_id=? ORDER BY id DESC""", (bid,)),
                 hide_index=True)

def testing():
    st.title("Burst and compression tests")
    st.warning("Enter limits only from an approved specification. Label demo limits as fictional.")
    kind = st.radio("Test", ["Burst", "Compression"], horizontal=True)
    units = ["kPa", "kg/cm2"] if kind == "Burst" else ["N", "kgf"]
    with st.expander("Add acceptance criteria"):
        with st.form("criteria"):
            material = st.text_input("Material or pack").strip()
            low = st.number_input("Minimum (optional)", value=None, min_value=0.0)
            high = st.number_input("Maximum (optional)", value=None, min_value=0.0)
            unit = st.selectbox("Unit", units)
            ref = st.text_input("Specification reference").strip()
            if st.form_submit_button("Save criteria"):
                if not material or not ref or (low is None and high is None):
                    st.error("Material, reference and at least one limit are required.")
                elif low is not None and high is not None and low > high:
                    st.error("Minimum cannot exceed maximum.")
                else:
                    db.run("""INSERT INTO criteria(test_type,material,min_value,max_value,unit,spec_ref)
                              VALUES(?,?,?,?,?,?)""", (kind, material, low, high, unit, ref))
                    st.success("Criteria saved.")
    bid, _ = pick_batch()
    crit = db.table("SELECT * FROM criteria WHERE test_type=?", (kind,))
    names = {0: "No approved criteria (Review)"}
    names.update({r["id"]: f"{r['material']} | {r['spec_ref']} | {r['unit']}" for _, r in crit.iterrows()})
    cid = st.selectbox("Criteria", list(names), format_func=names.get)
    value = st.number_input("Measured value", value=None, min_value=0.0)
    unit = st.selectbox("Measured unit", units)
    if st.button("Save test result"):
        if value is None:
            st.error("Enter the measured value.")
        else:
            chosen = crit[crit.id == cid].iloc[0] if cid else None
            result = rules.evaluate(value, unit, chosen)
            db.run("""INSERT INTO tests(batch_id,criteria_id,test_type,value,unit,result)
                      VALUES(?,?,?,?,?,?)""", (bid, int(cid) or None, kind, value, unit, result))
            st.info(f"Result: {result}")
    st.dataframe(db.table("""SELECT created_at, test_type, value, unit, result FROM tests
                             WHERE batch_id=? ORDER BY id DESC""", (bid,)), hide_index=True)

def reports():
    st.title("Reports")
    queries = {
        "Batches": None,
        "Inspections": "SELECT * FROM inspections",
        "Tests": "SELECT * FROM tests",
        "Issues": "SELECT * FROM issues",
    }
    choice = st.selectbox("Report", list(queries))
    df = db.batches() if choice == "Batches" else db.table(queries[choice])
    st.dataframe(df, hide_index=True)
    st.download_button("Download CSV", df.to_csv(index=False), f"{choice.lower()}.csv", "text/csv")

pages = [st.Page(f, title=t) for f, t in [
    (dashboard, "Dashboard"), (register, "Register"), (verify, "Verify batch"),
    (ocr_scan, "Scan label"), (inspection, "Inspection"), (testing, "Quality tests"),
    (reports, "Reports")]]
page = st.navigation(pages)
st.sidebar.caption("Student prototype. Not certified or regulatory compliant.")
page.run()
