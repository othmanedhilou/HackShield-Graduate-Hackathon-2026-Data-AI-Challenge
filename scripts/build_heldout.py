"""Build the held-out evaluation set from data/heldout/scenarios.json.

    python scripts/build_heldout.py sheet   # writes descriptions.csv (for the human writer) + expected-results.json
    python scripts/build_heldout.py build   # (next step) renders quote PDFs, copies photos, writes claims.json

The expected labels come from scenarios.json, which follows LABELLING_RULES.md
and was fixed before any run. Only the payout is computed here, with the rule
of section 2 of LABELLING_RULES.md.
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HELDOUT = ROOT / "data" / "heldout"

# Suggested writing style per scenario, to get a realistic mix. The writer is free.
LANG_CYCLE = ["Darija (Latin letters)", "French", "Darija + French mix", "Darija (Arabic script)",
              "French with typos / SMS style", "English", "Standard Arabic", "Darija (Latin letters)"]


def load() -> tuple[dict, dict[str, dict]]:
    spec = json.loads((HELDOUT / "scenarios.json").read_text(encoding="utf-8"))
    policies = {p["policy_id"]: p for p in json.loads((HELDOUT / "policies.json").read_text(encoding="utf-8"))}
    return spec, policies


def quote_totals(quote: dict, vat: float) -> tuple[float, float, float]:
    ht = sum(q * pu for _, q, pu in quote["lines"]) + sum(h * r for _, h, r in quote.get("labour", []))
    ht = round(ht, 2)
    tva = round(ht * vat, 2)
    return ht, tva, round(ht + tva, 2)


def claimed_amount(sc: dict, ttc: float | None) -> float:
    c = sc["claimed"]
    if "amount" in c:
        return float(c["amount"])
    if ttc is None:
        raise ValueError(f"{sc['id']}: claimed amount depends on a missing quote")
    if c.get("equals_quote"):
        return ttc
    return float(round(ttc * float(c["ratio"]), -1))  # customers ask round amounts


def expected_payout(sc: dict, policy: dict, claimed: float, ttc: float | None) -> float | None:
    if sc["expected"]["decision"] != "covered":
        return None
    base = min(claimed, ttc) if ttc is not None else claimed
    return round(max(0.0, base - float(policy["deductible_eur"])), 2)


def sheet() -> None:
    spec, policies = load()
    vat = spec["vat_rate"]
    expected = []
    for sc in spec["scenarios"]:
        ttc = quote_totals(sc["quote"], vat)[2] if sc["quote"] else None
        claimed = claimed_amount(sc, ttc)
        e = sc["expected"]
        expected.append({
            "claim_id": sc["id"], "category": sc["category"],
            "coverage_decision": e["decision"], "route": e["route"], "fraud_risk": e["fraud_risk"],
            "required_citations": e["citations"],
            "eligible_amount_eur": expected_payout(sc, policies[sc["policy_id"]], claimed, ttc),
            "claimed_amount_eur": claimed, "quote_total_ttc_eur": ttc,
        })
    (HELDOUT / "expected-results.json").write_text(json.dumps(expected, indent=2, ensure_ascii=False) + "\n",
                                                   encoding="utf-8")

    sheet_path = HELDOUT / "descriptions.csv"
    existing: dict[str, str] = {}
    if sheet_path.is_file():  # never overwrite descriptions already written
        with open(sheet_path, encoding="utf-8-sig", newline="") as f:
            existing = {r["scenario_id"]: r.get("description", "") for r in csv.DictReader(f)}
    with open(sheet_path, "w", encoding="utf-8-sig", newline="") as f:  # BOM so Excel shows Arabic correctly
        w = csv.writer(f)
        w.writerow(["scenario_id", "suggested_language", "what_happened (brief)", "description"])
        for i, sc in enumerate(spec["scenarios"]):
            w.writerow([sc["id"], LANG_CYCLE[i % len(LANG_CYCLE)], sc["brief"], existing.get(sc["id"], "")])
    filled = sum(1 for v in existing.values() if v.strip())
    print(f"wrote {sheet_path.relative_to(ROOT)} ({len(spec['scenarios'])} rows, {filled} descriptions kept)")
    print(f"wrote {(HELDOUT / 'expected-results.json').relative_to(ROOT)}")


# ---------------------------------------------------------------------------
# build: photos + PDF quotes + claims.json
# ---------------------------------------------------------------------------

def _eur(x: float) -> str:
    """French number format: 2 664,00"""
    s = f"{x:,.2f}"
    return s.replace(",", " ").replace(".", ",")


def _fr_date(iso: str) -> str:
    y, m, d = iso.split("-")
    return f"{d}/{m}/{y}"


def _quote_lines(sc: dict, vat: float) -> tuple[list[str], list[tuple[str, str, str, str]], tuple[float, float, float]]:
    q = sc["quote"]
    rows = [(label, f"{qty:g}", _eur(pu), _eur(qty * pu)) for label, qty, pu in q["lines"]]
    rows += [(f"{label} ({h:g} h x {_eur(r)})", f"{h:g}", _eur(r), _eur(h * r)) for label, h, r in q.get("labour", [])]
    totals = quote_totals(q, vat)
    num = f"DV-2026-{int(sc['id'].split('-')[1]) * 37 + 1100:05d}"
    header = [
        q["garage"].upper(),
        "Carrosserie - Mecanique - Peinture   |   Adresse : (fictive)",
        "DOCUMENT SYNTHETIQUE - jeu de test VeriClaim (aucune donnee reelle)",
        "",
        f"DEVIS DE REPARATION N° {num}",
        f"Date : {_fr_date(q['date'])}        Validité : 30 jours",
        "Client : (anonymisé)        Véhicule : berline, immatriculation XX-000-XX",
        f"Objet : réparation suite sinistre - {q['zone']}",
    ]
    return header, rows, totals


def render_quote_pdf(sc: dict, vat: float, path: Path) -> None:
    from fpdf import FPDF

    header, rows, (ht, tva, ttc) = _quote_lines(sc, vat)
    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 15)
    pdf.cell(0, 8, header[0], new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    for line in header[1:3]:
        pdf.cell(0, 5, line, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 7, header[4], new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    for line in header[5:]:
        pdf.cell(0, 6, line, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)
    widths = (100, 18, 32, 32)
    pdf.set_font("Helvetica", "B", 10)
    for w, title in zip(widths, ("Désignation", "Qté", "PU HT (EUR)", "Total HT (EUR)")):
        pdf.cell(w, 7, title, border=1, align="C")
    pdf.ln()
    pdf.set_font("Helvetica", "", 10)
    for label, qty, pu, total in rows:
        pdf.cell(widths[0], 7, label, border=1)
        pdf.cell(widths[1], 7, qty, border=1, align="C")
        pdf.cell(widths[2], 7, pu, border=1, align="R")
        pdf.cell(widths[3], 7, total, border=1, align="R")
        pdf.ln()
    pdf.ln(3)
    pdf.set_font("Helvetica", "", 10)
    for label, value in (("Total HT", ht), (f"TVA {vat * 100:g} %", tva)):
        pdf.cell(150, 6, label, align="R")
        pdf.cell(32, 6, f"{_eur(value)} EUR", align="R", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(150, 7, "Total TTC", align="R")
    pdf.cell(32, 7, f"{_eur(ttc)} EUR", align="R", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(6)
    pdf.set_font("Helvetica", "", 8)
    pdf.multi_cell(0, 4, "Devis gratuit. Pièces d'origine ou équivalentes. Bon pour accord : date et signature du client.")
    path.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(path))


def render_scanned_quote(sc: dict, vat: float, path: Path) -> None:
    """Image-only PDF (a phone photo of a paper quote): no text layer, as in real life."""
    from PIL import Image, ImageDraw, ImageFilter
    import random

    header, rows, (ht, tva, ttc) = _quote_lines(sc, vat)
    img = Image.new("L", (1240, 1754), 236)
    draw = ImageDraw.Draw(img)
    y = 80
    for line in header + [""] + [f"{l}   {q}   {pu}   {t}" for l, q, pu, t in rows] + \
            ["", f"Total HT {_eur(ht)} EUR", f"TVA {_eur(tva)} EUR", f"Total TTC {_eur(ttc)} EUR"]:
        draw.text((90, y), line, fill=40)
        y += 34
    rng = random.Random(sc["id"])
    img = img.rotate(rng.uniform(-3, 3), fillcolor=200, expand=False).filter(ImageFilter.GaussianBlur(1.6))
    path.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(path, "PDF", resolution=150)


def build() -> None:
    import shutil
    from PIL import Image, ImageFilter

    spec, policies = load()
    vat = spec["vat_rate"]
    photos_dir = HELDOUT / "photos"
    manifest = json.loads((photos_dir / "manifest.json").read_text(encoding="utf-8"))
    pool: dict[str, list[str]] = {}
    for p in sorted(manifest["photos"], key=lambda p: (p["spare"], p["file"])):
        pool.setdefault(p["slot"], []).append(p["file"])

    with open(HELDOUT / "descriptions.csv", encoding="utf-8-sig", newline="") as f:
        descriptions = {r["scenario_id"]: (r.get("description") or "").strip() for r in csv.DictReader(f)}
    missing = [i for i, d in descriptions.items() if not d]
    if missing:
        print(f"WARNING: {len(missing)} description(s) still empty: {', '.join(missing)}")

    generated = HELDOUT / "generated"
    if generated.exists():
        shutil.rmtree(generated)
    first_photo: dict[str, str] = {}
    claims = []
    for sc in spec["scenarios"]:
        attachments: list[str] = []
        for i, ph in enumerate(sc["photos"]):
            if "reuse_from" in ph:
                rel = first_photo[ph["reuse_from"]]
            else:
                src = pool[ph["slot"]].pop(0)
                rel = f"photos/{src}"
                if ph.get("degrade") == "tiny":
                    out = generated / f"{sc['id']}-photo.jpg"
                    out.parent.mkdir(parents=True, exist_ok=True)
                    with Image.open(photos_dir / src) as im:
                        small = im.convert("RGB")
                        small.thumbnail((150, 150))
                        small.filter(ImageFilter.GaussianBlur(2)).save(out, quality=40)
                    rel = out.relative_to(HELDOUT).as_posix()
            first_photo.setdefault(sc["id"], rel)
            attachments.append(rel)
        ttc = None
        if sc["quote"]:
            ttc = quote_totals(sc["quote"], vat)[2]
            out = generated / f"{sc['id']}-devis.pdf"
            if sc["quote"].get("format") == "scanned_pdf":
                render_scanned_quote(sc, vat, out)
            else:
                render_quote_pdf(sc, vat, out)
            attachments.append(out.relative_to(HELDOUT).as_posix())
        claims.append({
            "claim_id": sc["id"], "policy_id": sc["policy_id"],
            "incident": {"date": sc["incident_date"], "type": sc["declared_type"],
                         "description": descriptions.get(sc["id"], "")},
            "estimated_amount_eur": claimed_amount(sc, ttc),
            "attachments": attachments, "reported_by": "policyholder",
        })
    (HELDOUT / "claims.json").write_text(json.dumps(claims, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {len(claims)} claims to data/heldout/claims.json, files in data/heldout/generated/")


def main() -> int:
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "sheet":
        sheet()
        return 0
    if cmd == "build":
        build()
        return 0
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main())
