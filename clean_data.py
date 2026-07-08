import glob
import os
import sys
from datetime import datetime

import pandas as pd

DATA_DIR = "data"
OUTPUT_DIR = "output"

KURZ_EUR_CZK = 24.20

log_lines = []

def log(msg: str):
    print(msg)
    log_lines.append(msg)

PLATFORM_CONFIGS = {
    "Meta": {
        "folder": "meta_monthly",
        "sheet_name": "Meta Ads Export",
        "column_map": {
            "datum": "Datum",
            "klient": "Klient",
            "kampan": "Kampan",
            "zobrazeni": "Zobrazeni",
            "kliky": "Kliky",
            "cena_czk": "Cena",
            "konverze": "Konverze",
        },
        "date_format": None,
        "currency": "CZK",
        "campaign_fixes": {"brand_CZ": "Brand_CZ", "Brand CZ": "Brand_CZ"},
    },
    "Google": {
        "folder": "google_monthly",
        "sheet_name": "Google Ads Export",
        "column_map": {
            "Date": "Datum",
            "Client": "Klient",
            "Campaign Name": "Kampan",
            "Impressions": "Zobrazeni",
            "Clicks": "Kliky",
            "Cost (CZK)": "Cena",
            "Conv.": "Konverze",
        },
        "date_format": "%d/%m/%Y",
        "currency": "CZK",
    },
    "TikTok": {
        "folder": "tiktok_monthly",
        "sheet_name": "TikTok Ads Export",
        "column_map": {
            "report_date": "Datum",
            "client": "Klient",
            "ad_name": "Kampan",
            "impressions": "Zobrazeni",
            "clicks": "Kliky",
            "spend_eur": "Cena",
            "purchases": "Konverze",
        },
        "date_format": "%Y-%m-%d",
        "currency": "EUR",
    },
}

def load_all_files(folder: str, sheet_name: str) -> pd.DataFrame:
    pattern = os.path.join(DATA_DIR, folder, "*.xlsx")
    files = sorted(glob.glob(pattern))
    if not files:
        log(f"  VAROVANI: ve slozce {folder} nebyl nalezen zadny .xlsx soubor.")
        return pd.DataFrame()

    frames = []
    for f in files:
        try:
            df = pd.read_excel(f, sheet_name=sheet_name)
            df["__zdrojovy_soubor"] = os.path.basename(f)
            frames.append(df)
            log(f"  Nacten soubor: {os.path.basename(f)} ({len(df)} radku)")
        except Exception as e:
            log(f"  CHYBA pri cteni souboru {f}: {e}")

    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True)

def clean_platform(platform_name: str, config: dict) -> pd.DataFrame:
    raw = load_all_files(config["folder"], config["sheet_name"])
    if raw.empty:
        return raw

    df = raw.rename(columns=config["column_map"]).copy()

    if config["date_format"]:
        df["Datum"] = pd.to_datetime(df["Datum"], format=config["date_format"], errors="coerce")
    else:
        df["Datum"] = pd.to_datetime(df["Datum"], errors="coerce")

    invalid_dates = df["Datum"].isna().sum()
    if invalid_dates:
        log(f"  VAROVANI ({platform_name}): {invalid_dates} radku ma neplatne datum - odstraneno.")
        df = df[df["Datum"].notna()]

    for col in ["Zobrazeni", "Kliky", "Konverze", "Cena"]:
        df[col] = (
            df[col].astype(str)
            .str.replace("\u00a0", "", regex=False)
            .str.replace(" ", "", regex=False)
            .str.replace(",", ".", regex=False)
        )
        df[col] = pd.to_numeric(df[col], errors="coerce")

    for col in ["Zobrazeni", "Kliky", "Konverze"]:
        non_integer_mask = df[col].notna() & (df[col] % 1 != 0)
        if non_integer_mask.any():
            n = non_integer_mask.sum()
            log(f"  VAROVANI ({platform_name}): {n} radku ma neceke cislo ve sloupci {col} - nahrazeno null.")
            df.loc[non_integer_mask, col] = pd.NA

    if config["currency"] == "EUR":
        df["Cena"] = df["Cena"] * KURZ_EUR_CZK

    if "campaign_fixes" in config:
        df["Kampan"] = df["Kampan"].astype(str).str.strip().replace(config["campaign_fixes"])

    before = len(df)
    df = df.drop_duplicates(subset=["Klient", "Datum", "Kampan", "Zobrazeni", "Kliky", "Cena", "Konverze"])
    removed = before - len(df)
    if removed:
        log(f"  INFO ({platform_name}): odstraneno {removed} presne duplicitnich radku.")

    df["Platforma"] = platform_name
    return df[["Platforma", "Klient", "Datum", "Kampan", "Zobrazeni", "Kliky", "Cena", "Konverze"]]

def main():
    log(f"=== Beh pipeline: {datetime.now().isoformat(timespec='seconds')} ===")
    log(f"Pouzity kurz EUR/CZK: {KURZ_EUR_CZK}")

    os.makedirs(OUTPUT_DIR, exist_ok=True)

    cleaned_frames = []
    for platform_name, config in PLATFORM_CONFIGS.items():
        log(f"\nZpracovavam platformu: {platform_name}...")
        cleaned = clean_platform(platform_name, config)
        log(f"  -> {len(cleaned)} radku po vycisteni")
        cleaned_frames.append(cleaned)

    log("\nSpojovani do sjednocene tabulky...")
    unified = pd.concat(cleaned_frames, ignore_index=True)

    expected = sum(len(f) for f in cleaned_frames)
    log(f"Celkem radku ve sjednocene tabulce: {len(unified)} (ocekavano: {expected})")
    if len(unified) != expected:
        log("CHYBA: soucet radku po spojeni nesedi s ocekavanym souctem!")
        sys.exit(1)

    log("\nSouhrn podle platformy:")
    summary = unified.groupby("Platforma").agg(
        Radku=("Kampan", "count"),
        Utrata=("Cena", "sum"),
        Konverze=("Konverze", "sum"),
    )
    log(summary.to_string())

    out_path = os.path.join(OUTPUT_DIR, "unified_report.csv")
    unified.to_csv(out_path, index=False, encoding="utf-8-sig")
    log(f"\nVystup ulozen do: {out_path}")

    with open(os.path.join(OUTPUT_DIR, "run_log.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(log_lines))

    log("=== Hotovo ===")


if __name__ == "__main__":
    main()