import streamlit as st
import pandas as pd
import re
import ast
from datetime import datetime

st.set_page_config(page_title="ICS QA Checker", layout="wide")

# --- Junk character check ---
CHECK_WORDS = [
    "&amp", "&lt", "&nbsp", "&quot", "&deg", "&#", "</", "&reg", "<br",
    "<sup", "&apos", "&plus", "&gt;", "<frame>", "<span>", "<style>",
    "<p>", "<footer>", "\u2009", "\xa0",
    "accent-color:", "align-content:", "align-items:", "align-self:", "alignment-baseline:",
    "all:", "animation:", "animation-delay:", "animation-direction:", "animation-duration:",
    "z-index:", "zoom:"
]

def contains_check_words(cell) -> bool:
    if pd.isna(cell):
        return False
    return any(word in str(cell) for word in CHECK_WORDS)

# --- Clean HTML safely ---
def clean_description_html(raw_html: str) -> str:
    if not raw_html or pd.isna(raw_html):
        return ""
    text = str(raw_html)
    text = re.sub(r"<table.*?>.*?</table>", "", text, flags=re.DOTALL)
    text = re.sub(r"<.*?>", "", text)
    bad_entities_pattern = r"(&amp;|&lt;|&nbsp;|&quot;|&deg;|&reg;|&apos;|&plus;|&gt;|&#\d+;)"
    text = re.sub(bad_entities_pattern, "", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"_x000D_", " ", text).strip()
    return text

# --- Add Issue Helper ---
def add_issue(issues, row, col, msg, description=None, cleaned_html=None):
    issues.append({
        "sr.no": len(issues) + 1,
        "sku": row.get("sku", ""),
        "pdp_url": row.get("pdp_url", ""),
        "name": row.get("name", ""),
        "column": col,
        "issue": msg,
        "value": row.get(col, ""),
        "description": description,
        "removes_description_html": cleaned_html
    })

# --- Validators ---
def validate_attributes(attr_value):
    if pd.isna(attr_value):
        return False, "Attributes is blank"
    try:
        parsed = ast.literal_eval(str(attr_value))
        if parsed == []: return True, None
        if isinstance(parsed, list) and all(isinstance(d, dict) for d in parsed):
            for d in parsed:
                if not all(k in d for k in ["name", "group", "value"]):
                    return False, "Attributes dict missing required keys"
            return True, None
        return False, "Attributes is not list-of-dicts"
    except:
        return False, "Attributes is invalid format"

def validate_features(features_value):
    if pd.isna(features_value): return False, "Features is blank"
    try:
        parsed = ast.literal_eval(str(features_value))
        if parsed == []: return True, None
        if isinstance(parsed, list) and all(isinstance(d, dict) for d in parsed):
            for d in parsed:
                if not all(k in d for k in ["text", "group"]):
                    return False, "Features dict missing keys"
            return True, None
        return False, "Features is not list-of-dicts"
    except:
        return False, "Features is invalid format"

def validate_scrape_metadata(meta_value, pdp_url):
    if pd.isna(meta_value): return False, "Scrape metadata blank"
    try:
        parsed = ast.literal_eval(str(meta_value))
        if not isinstance(parsed, dict): return False, "Scrape metadata must be dict"
        if not all(k in parsed for k in ["url","breadcrumbs","date_visited"]):
            return False, "Scrape metadata missing required keys"
        if parsed["url"] != pdp_url: return False, "URL mismatch"

        breadcrumbs = parsed["breadcrumbs"]
        if not breadcrumbs or breadcrumbs[0].get("name","").lower() != "home":
            return False, "Breadcrumbs must start with 'home'"

        datetime.strptime(parsed["date_visited"], "%Y-%m-%dT%H:%M:%S.%fZ")
        return True, None
    except:
        return False, "Scrape metadata invalid format"

def validate_price(price_value):
    if pd.isna(price_value): return False, "Price blank"
    sval = str(price_value).strip()
    if sval in ["","N/A","[]"]: return False, "Price blank/N/A/empty list"
    try:
        parsed = ast.literal_eval(sval)
        if len(parsed)==1 and "price_string" in parsed[0] and parsed[0]["price_string"].lower()=="call for price":
            return True, None
        for idx,item in enumerate(parsed):
            if not all(k in item for k in ["min_qty","price","currency"]): return False, f"Price dict missing keys at {idx}"
            if float(item["min_qty"])==0: return False, f"min_qty 0 at {idx}"
            if float(item["price"])==0: return False, f"price 0 at {idx}"
            if not item["currency"] or str(item["currency"]).strip().lower()=="none":
                return False, f"currency invalid at {idx}"
        return True,None
    except:
        return False,"Price invalid format"

def validate_assets(assets_value, main_image):
    if pd.isna(assets_value): return False,"Assets blank"
    sval = str(assets_value).strip()
    if sval in ["","N/A"]: return False,"Assets cannot be blank/N/A (use [])"
    try:
        parsed = ast.literal_eval(sval)
        if parsed==[]: return True,None
        for idx,asset in enumerate(parsed):
            if not all(k in asset for k in ["name","source","sha256","type","media_type"]):
                return False,f"Asset missing keys at {idx}"
            if "html" in str(asset.get("media_type","")).lower():
                return False,f"Invalid media_type html at {idx}"
            if main_image:
                try:
                    mi = ast.literal_eval(str(main_image))
                    if isinstance(mi,dict) and asset.get("source")==mi.get("source"):
                        return False,f"Asset source same as main_image at {idx}"
                except: pass
        return True,None
    except: return False,"Assets invalid format"

def validate_main_image(main_image_value):
    if pd.isna(main_image_value) or str(main_image_value).strip() in ["","N/A"]: return True,None
    try:
        parsed = ast.literal_eval(str(main_image_value))
        if not isinstance(parsed,dict): return False,"Main image must be dict"
        if not all(k in parsed for k in ["name","source","sha256","type","media_type"]):
            return False,"Main image missing keys"
        if "html" in str(parsed.get("media_type","")).lower(): return False,"Main image media_type invalid"
        return True,None
    except: return False,"Main image invalid format"

# --- Main QA ---
def run_qa(df):
    issues=[]
    vendor_static = df["vendor_name"].mode()[0] if "vendor_name" in df.columns else None
    uom_static = df["uom"].mode()[0] if "uom" in df.columns else None
    sku_unit_static = df["sku_unit"].mode()[0] if "sku_unit" in df.columns else None

    df["_slug"] = df.apply(lambda r:f"{r.get('sku','')}{r.get('pdp_url','')}{r.get('name','')}",axis=1)
    duplicate_slugs = df[df.duplicated("_slug",keep=False)]["_slug"].tolist()

    for _,row in df.iterrows():
        slug = row.get("_slug","")
        if slug in duplicate_slugs: add_issue(issues,row,"sku/pdp_url/name","Duplicate sku+pdp_url+name")

        # vendor_name
        if not row.get("vendor_name") or str(row["vendor_name"]).strip().upper() in ["","N/A"]:
            add_issue(issues,row,"vendor_name","Vendor name blank/N/A")
        elif vendor_static and row["vendor_name"]!=vendor_static:
            add_issue(issues,row,"vendor_name",f"Vendor name should be '{vendor_static}'")

        # sku
        sku=str(row.get("sku",""))
        if sku.strip().upper() in ["","N/A"]: add_issue(issues,row,"sku","SKU blank/N/A")
        elif len(sku)>50: add_issue(issues,row,"sku","SKU length >50 chars")

        # pdp_url
        url=str(row.get("pdp_url",""))
        if url.strip().upper() in ["","N/A"]: add_issue(issues,row,"pdp_url","PDP URL blank/N/A")
        else:
            if not url.startswith("https://"): add_issue(issues,row,"pdp_url","URL not start with https://")
            if len(url)>300: add_issue(issues,row,"pdp_url","URL length >300 chars")
            if vendor_static and vendor_static.lower() not in url.lower():
                add_issue(issues,row,"pdp_url","Vendor missing in URL")

        # name
        name=str(row.get("name",""))
        if name.strip().upper() in ["","N/A"]: add_issue(issues,row,"name","Name blank/N/A")
        if contains_check_words(name): add_issue(issues,row,"name","Name contains junk/HTML/CSS")
        if "   " in name: add_issue(issues,row,"name","Name has extra spaces")

        # description
        desc_val=str(row.get("description","")) if pd.notna(row.get("description")) else ""
        html_val=str(row.get("description_html","")) if pd.notna(row.get("description_html")) else ""
        cleaned_html = clean_description_html(html_val)
        cleaned_html = clean_description_html(cleaned_html)
        if desc_val.strip().upper()=="N/A" or len(desc_val.strip())<=1:
            add_issue(issues,row,"description","Description N/A or 1 char",description=desc_val,cleaned_html=cleaned_html)
        if desc_val.strip()=="" and cleaned_html.strip() not in ["","N/A"]:
            add_issue(issues,row,"description_html","Desc blank but description_html has content",description=desc_val,cleaned_html=cleaned_html)
        if desc_val.strip()!="" and cleaned_html.strip() in ["","N/A"]:
            add_issue(issues,row,"description_html","Desc has content but description_html blank",description=desc_val,cleaned_html=cleaned_html)
        if desc_val.strip() and cleaned_html.strip() and desc_val.strip()!=cleaned_html.strip():
            add_issue(issues,row,"description_html","Description mismatch after cleaning",description=desc_val,cleaned_html=cleaned_html)

        # attributes
        valid,msg=validate_attributes(row.get("attributes",""))
        if not valid: add_issue(issues,row,"attributes",msg,description=row.get("attributes",""))

        # features
        valid,msg=validate_features(row.get("features",""))
        if not valid: add_issue(issues,row,"features",msg,description=row.get("features",""))

        # _scrape_metadata
        valid,msg=validate_scrape_metadata(row.get("_scrape_metadata",""),row.get("pdp_url",""))
        if not valid: add_issue(issues,row,"_scrape_metadata",msg,description=row.get("_scrape_metadata",""))

        # price
        valid,msg=validate_price(row.get("price",""))
        if not valid: add_issue(issues,row,"price",msg,description=row.get("price",""))

        # assets
        valid,msg=validate_assets(row.get("assets",""),row.get("main_image",""))
        if not valid: add_issue(issues,row,"assets",msg,description=row.get("assets",""))

        # main_image
        valid,msg=validate_main_image(row.get("main_image",""))
        if not valid: add_issue(issues,row,"main_image",msg,description=row.get("main_image",""))

        # uom
        if not row.get("uom") or str(row["uom"]).upper() in ["","N/A"]:
            add_issue(issues,row,"uom","UOM blank/N/A")
        elif uom_static and row["uom"]!=uom_static:
            add_issue(issues,row,"uom",f"UOM should be '{uom_static}'")

        # sku_unit
        if not row.get("sku_unit") or str(row["sku_unit"]).upper() in ["","N/A"]:
            add_issue(issues,row,"sku_unit","SKU Unit blank/N/A")
        elif sku_unit_static and row["sku_unit"]!=sku_unit_static:
            add_issue(issues,row,"sku_unit",f"SKU Unit should be '{sku_unit_static}'")

        # sku_quantity
        if not row.get("sku_quantity") or str(row["sku_quantity"]).upper() in ["","N/A","0","0.0"]:
            add_issue(issues,row,"sku_quantity","SKU Quantity blank/N/A/0")

        # quantity_increment
        if not row.get("quantity_increment") or str(row["quantity_increment"]).upper() in ["","N/A","0","0.0"]:
            add_issue(issues,row,"quantity_increment","Quantity Increment blank/N/A/0")

        # available_to_checkout
        if str(row.get("available_to_checkout","")).lower() not in ["true","false"]:
            add_issue(issues,row,"available_to_checkout","Invalid value (must be true/false)")

        # in_stock
        if str(row.get("in_stock","")).lower() not in ["true","false"]:
            add_issue(issues,row,"in_stock","Invalid value (must be true/false)")

        # manufacturer
        if not row.get("manufacturer") or str(row["manufacturer"]).upper() in ["","N/A"]:
            add_issue(issues,row,"manufacturer","Manufacturer blank/N/A")

    return pd.DataFrame(issues,columns=["sr.no","sku","pdp_url","name","column","issue","value","description","removes_description_html"])

# --- Streamlit UI ---
st.title("ICS QA Checker")
uploaded = st.file_uploader("Upload Excel file", type=["xlsx"])
if uploaded:
    df = pd.read_excel(uploaded)
    st.success(f"Loaded {len(df)} rows")
    if st.button("Run QA Checks"):
        with st.spinner("Running QA checks..."):
            report = run_qa(df)
            st.success(f"QA completed: {len(report)} issues found")
            st.dataframe(report)
            st.download_button("Download QA Report", report.to_excel(index=False), "qa_report.xlsx")
