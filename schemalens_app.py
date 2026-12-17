"""
SchemaLens app (v2)
--------------------
Run:   python schemalens_app.py
A window opens so you can browse for a CSV or Excel file. The program then saves
two files in an "output" folder next to this script and opens the first one:

  <name>_schemalens.html   report with an interactive Chen-style ER diagram
                            (hover a table to see its evidence) and a
                            Column -> Confidence -> Why -> Evidence table
  <name>_schemalens.xlsx   the same findings as an Excel workbook
                            (needs:  pip install openpyxl)

Skip the window:   python schemalens_app.py mydata.csv
Add --no-browser to save the files without opening the report.
Needs core.py and pipeline.py in the same folder.
"""
import ast
import html
import json
import math
import re
import sys
import warnings
import webbrowser
from collections import Counter
from pathlib import Path

import pandas as pd

from pipeline import analyze, id_like

# ---------------------------------------------------------------- settings
CFG = {
    "max_rows": 50000,        # larger files are sampled down to this
    "conf_cap": 95,           # data alone can never prove design intent
    "list_min_share": 0.01,   # at least 1% of cells must hold 2+ items
    "list_min_repeat": 0.10,  # at least 10% of items must recur across rows
    "list_strong": 60,        # confidence at/above: split into a link table
    "list_possible": 35,      # confidence at/above: flag as a possible list
    "date_parse_rate": 0.90,  # share of values that must parse as dates
}


# ------------------------------------------------------- picking the file
def pick_file():
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        path = filedialog.askopenfilename(
            title="Choose a CSV or Excel file",
            filetypes=[("Data files", "*.csv *.xlsx *.xls"), ("All files", "*.*")])
        root.destroy()
        return path
    except Exception:
        return input("Type the full path of your CSV or Excel file: ").strip().strip('"')


def _read_csv_text(path):
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue

def load(path):
    if path.lower().endswith(".csv"):
        import csv, io
        text = _read_csv_text(path)
        lines = text.split("\n")
        body = [l for l in lines if l.strip() and not l.lstrip().startswith("#")]
        sample = "\n".join(body[:50])
        try:
            delim = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
        except csv.Error:
            delim = ","
        # skip single-field title lines above a multi-column header
        counts = [len(next(csv.reader([l], delimiter=delim), [])) for l in body[:30]]
        modal = max(set(counts), key=counts.count) if counts else 1
        start = next((i for i, c in enumerate(counts) if c > 1), 0) if modal > 1 else 0
        clean_text = "\n".join(body[start:]) if start or len(body) != len(lines) else text
        return pd.read_csv(io.StringIO(clean_text), sep=delim, low_memory=False)
    return pd.read_excel(path)   # first sheet; needs: pip install openpyxl


# ----------------------------------------------------------------- helpers
def safe(name):
    s = re.sub(r"\W+", "_", str(name)).strip("_")
    return "col" if not s else s


def label_for(col):
    base = re.sub(r"[_ ]?(id|key|code)$", "", str(col), flags=re.I) or str(col)
    base = safe(base)
    return base[0].upper() + base[1:]


def is_text(s):
    return pd.api.types.is_string_dtype(s) or pd.api.types.is_object_dtype(s)


def sample_factor(n):
    return n / (n + 20)


def conf_class(c):
    if c is None:
        return "none"
    return "hi" if c >= 75 else ("mid" if c >= 45 else "lo")


def short(text, n):
    text = str(text)
    return text if len(text) <= n else text[: n - 3] + "..."


# ------------------------------------------------- dates and list columns
def date_columns(df):
    found = {}
    for col in df.columns:
        s = df[col]
        if not is_text(s):
            continue
        s = s.dropna().astype(str)
        if len(s) == 0 or s.str.fullmatch(r"\s*\d+\s*").mean() > 0.5:
            continue
        sample = s.sample(min(len(s), 200), random_state=0)
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                parsed = pd.to_datetime(sample, errors="coerce", format="mixed")
            rate = parsed.notna().mean()
        except Exception:
            continue
        if rate >= CFG["date_parse_rate"]:
            found[col] = rate
    return found


def detect_lists(df, dates):
    """Find text columns that hold several items in one cell."""
    rows = []
    for col in df.columns:
        if col in dates or not is_text(df[col]):
            continue
        s = df[col].dropna().astype(str)
        s = s[s.str.strip() != ""]
        if len(s) == 0:
            continue
        sep = max([",", ";", "|"], key=lambda p: s.str.contains(re.escape(p)).mean())
        if not s.str.contains(re.escape(sep)).any():
            continue
        pieces = [[p.strip() for p in v.split(sep) if p.strip()] for v in s]
        counts = [len(p) for p in pieces]
        n_cells, n_multi = len(s), sum(1 for c in counts if c >= 2)
        items = [i for p in pieces for i in p]
        cnt = Counter(items)
        share = n_multi / n_cells
        repeat = sum(v for v in cnt.values() if v >= 2) / len(items)
        avg_len = sum(map(len, items)) / len(items)
        example = next((v for v, c in zip(s, counts) if c >= 2), "")

        reason = ""
        if len(set(counts)) == 1:
            reason = ("every cell has the same number of pieces, so it is a fixed format "
                      "(like a date or 'last, first'), not a list")
        elif share < CFG["list_min_share"]:
            reason = f"only {share:.1%} of cells have more than one item"
        elif repeat < CFG["list_min_repeat"]:
            reason = ("the pieces almost never repeat across rows, so this is ordinary "
                      "text, not a list of reusable items")

        parts = [("cells with several items", 25 * min(1, share / 0.10), 25),
                 ("items recur across rows", 45 * min(1, repeat / 0.30), 45),
                 ("short items", 15 * min(1, max(0, (80 - avg_len) / 50)), 15),
                 ("enough rows", 15 * sample_factor(n_cells), 15)]
        total = sum(p for _, p, _ in parts)
        score = round(min(CFG["conf_cap"], total))
        breakdown = (" + ".join(f"{a} {b:.0f}/{c}" for a, b, c in parts)
                     + f" = {total:.0f}" + (" (capped)" if total > CFG["conf_cap"] else ""))
        if reason:
            verdict = "no"
        elif score >= CFG["list_strong"]:
            verdict = "list"
        elif score >= CFG["list_possible"]:
            verdict = "possible"
        else:
            verdict = "no"
        rows.append({"column": col, "sep": sep, "n_cells": n_cells, "n_multi": n_multi,
                     "share": share, "items": len(items), "distinct": len(cnt),
                     "repeat": repeat, "avg_len": avg_len, "max_items": max(counts),
                     "example": short(example, 70), "reason": reason, "passes": not reason,
                     "score": score, "breakdown": breakdown, "verdict": verdict})
    return rows


# ---------------------------------------------------- confidence scorecards
def pk_score(n, ties, pk):
    ids = sum(id_like(c) for c in pk)
    name_pts = 20 if ids == len(pk) else (10 if ids else 0)
    parts = [("unique and complete", 40, 40), ("enough rows", 15 * sample_factor(n), 15),
             ("no equally small rival keys", 25 / ties, 25), ("ID-like name", name_pts, 20)]
    total = sum(p for _, p, _ in parts)
    text = (" + ".join(f"{a} {b:.0f}/{c}" for a, b, c in parts) + f" = {total:.0f}"
            + (" (capped at 95)" if total > CFG["conf_cap"] else ""))
    return round(min(CFG["conf_cap"], total)), text


def fd_score(err, per, distinct_y, n, uncertain):
    parts = [("no violations", 45 * max(0, 1 - err / 0.05), 45),
             ("determinant repeats", 25 * min(1, max(0, per - 1) / 4), 25),
             ("target has variety", 15 * min(1, distinct_y / 5), 15),
             ("enough rows", 15 * sample_factor(n), 15)]
    total = sum(p for _, p, _ in parts)
    text = " + ".join(f"{a} {b:.0f}/{c}" for a, b, c in parts) + f" = {total:.0f}"
    score = min(CFG["conf_cap"], total)
    if total > CFG["conf_cap"]:
        text += " (capped at 95)"
    if uncertain and score > 45:
        score = 45
        text += " (capped at 45: the checker flagged this as weak)"
    return round(score), text


# --------------------------------------------------------- proposed design
def build_design(df, res, lists):
    """Split the flat table into proposed tables using the discovered FDs.

    1. A determinant with at least one confirmed dependency becomes an entity table.
    2. A column goes to the entity that determines it; if several do, to the one with
       the fewest distinct values (the more general entity).
    3. A column backed only by uncertain dependencies moves only when exactly one
       entity claims it (and is marked uncertain); if several compete it stays put.
    4. Everything else stays in the main table, which keeps the primary key.
    5. Columns that hold lists get their own table, linked many-to-many.
    """
    cols = list(res["profile"]["column"])
    df = df[cols]
    n = len(df)
    ratings = res["fd_ratings"]
    pk = list(res["primary_key"]) if res["primary_key"] else []
    distinct = {c: df[c].nunique() for c in cols}
    err_of = {(l[0], r): e for l, r, e in res["fds"]}

    ties = sum(1 for k in res["keys"] if len(k) == len(pk)) if pk else 0
    pk_conf, pk_text = pk_score(n, ties, pk) if pk else (None, "no candidate key found")

    fdinfo = {}
    for (lhs, rhs), rating in ratings.items():
        if rating.startswith("trivial"):
            continue
        x = lhs[0]
        sub = df.dropna(subset=[x, rhs])
        per = len(sub) / max(sub[x].nunique(), 1)
        unc = rating.startswith("uncertain")
        conf, text = fd_score(err_of[(x, rhs)], per, distinct[rhs], n, unc)
        fdinfo[(x, rhs)] = {"err": err_of[(x, rhs)], "per": per, "unc": unc, "conf": conf,
                            "text": text, "distinct_y": distinct[rhs]}

    entities = {x for (x, c), f in fdinfo.items() if not f["unc"]}
    claims = {}
    for (x, c), f in fdinfo.items():
        if x in entities and c != x and c not in pk and c not in entities:
            claims.setdefault(c, []).append(x)

    owner, owner_unc, ambiguous = {}, {}, {}
    for c, xs in claims.items():
        confirmed = [x for x in xs if not fdinfo[(x, c)]["unc"]]
        if confirmed:
            pool, unc = confirmed, False
        elif len(xs) == 1:
            pool, unc = xs, True
        else:
            ambiguous[c] = xs
            continue
        owner[c] = min(pool, key=lambda e: (distinct[e], e))
        owner_unc[c] = unc

    entities = set(owner.values())
    used = set()

    def unique_name(base):
        name, i = base, 2
        while name in used:
            name, i = f"{base}_{i}", i + 1
        used.add(name)
        return name

    tables, entity_table = [], {}
    for x in [c for c in cols if c in entities]:
        moved = [c for c in cols if owner.get(c) == x]
        confs = [fdinfo[(x, c)]["conf"] for c in moved]
        t = {"name": unique_name(label_for(x)), "kind": "entity", "pk": [x],
             "cols": [x] + moved, "conf": round(sum(confs) / len(confs)) if confs else None,
             "evidence": [f"{x} -> {c}: error {fdinfo[(x, c)]['err']:.4f}, "
                          f"{fdinfo[(x, c)]['per']:.1f} rows per {x} value, "
                          f"confidence {fdinfo[(x, c)]['conf']}%" for c in moved]}
        tables.append(t)
        entity_table[x] = t

    if len(pk) == 1:
        main_base = label_for(pk[0])
    elif pk:
        main_base = "_".join(label_for(c) for c in pk)
    else:
        main_base = "Main_table"
    # Infer a display name from a descriptive *Name field, not a serial key.
    if len(pk) == 1 and re.fullmatch(r"(?:slno|sno|serialnumber|serialno|rowid|id|number|no)", re.sub(r"[^a-z0-9]", "", pk[0].lower())):
        stems = [re.sub(r"[_ ]?name$", "", c, flags=re.I) for c in cols if c not in owner and re.search(r"name$", c, re.I)]
        stems = [x for x in stems if x]
        main_base = label_for(stems[0]) if len(stems) == 1 else "Main_table"
    main = {"name": unique_name(main_base), "kind": "main", "pk": pk,
            "cols": [c for c in cols if c not in owner], "conf": pk_conf,
            "evidence": [f"primary key {pk}: {pk_text}"] if pk else [pk_text]}
    tables.insert(0, main)

    rels = []
    for t in tables:
        t["fk"] = []
        for c in t["cols"]:
            if c in entity_table and entity_table[c] is not t:
                t["fk"].append(c)
                rels.append({"parent": entity_table[c]["name"], "child": t["name"],
                             "col": c, "kind": "fk"})

    if main["fk"] and main["cols"] and all(c in main["fk"] for c in main["cols"]) \
            and len(main["fk"]) >= 2:
        main["kind"] = "relationship"

    list_tables = []
    for r in lists:
        if r["verdict"] != "list":
            continue
        name = unique_name(r["column"][0].upper() + safe(r["column"])[1:])
        t = {"name": name, "kind": "list", "pk": [r["column"]], "cols": [r["column"]],
             "fk": [], "conf": r["score"], "list": r,
             "evidence": [f"{r['n_multi']:,} of {r['n_cells']:,} cells hold 2+ items",
                          r["breakdown"]]}
        list_tables.append(t)
        rels.append({"parent": main["name"], "child": name, "col": r["column"], "kind": "list"})
    tables += list_tables

    notes = []
    for c, o in owner.items():
        if owner_unc[c]:
            notes.append(f"{c} was placed in the {entity_table[o]['name']} table because of one "
                         f"weak dependency ({o} -> {c}). Please check it.")
    for c, xs in ambiguous.items():
        notes.append(f"{c} is claimed by several weak dependencies ({', '.join(xs)}), so it "
                     f"stays in the {main['name']} table.")
    for r in lists:
        if r["verdict"] == "possible":
            notes.append(f"{r['column']} may hold lists ({r['score']}% confidence), but the "
                         f"evidence is mixed, so it was left in place.")

    return {"df": df, "main": main, "tables": tables, "rels": rels, "pk": pk,
            "pk_conf": pk_conf, "pk_text": pk_text, "ties": ties, "fdinfo": fdinfo,
            "owner": owner, "owner_unc": owner_unc, "ambiguous": ambiguous,
            "claims": claims, "entities": entities, "entity_table": entity_table,
            "notes": notes}


# ------------------------------------------------- column-by-column findings
def equivalence_groups(res):
    groups = []
    for e in res["evidence"]:
        m = re.match(r"^(\[.*\]) carry the same information", e["claim"])
        if m:
            try:
                groups.append(ast.literal_eval(m.group(1)))
            except Exception:
                pass
    return groups


def build_findings(df, res, design, lists, dates, constants):
    prof = res["profile"].set_index("column")
    main, pk, n = design["main"], design["pk"], len(design["df"])
    list_by_col = {r["column"]: r for r in lists}
    groups = equivalence_groups(res)
    fd = design["fdinfo"]

    def equiv_note(c):
        for g in groups:
            if c in g:
                others = [o for o in g if o != c]
                return (f" {c} and {', '.join(others)} identify each other one-to-one, so "
                        f"either could serve as the identifier; the choice rests on naming.")
        return ""

    def agree(err):
        return "(no exceptions)" if err == 0 else f"(in {100 * (1 - err):.1f}% of rows)"

    rows = []
    for c in df.columns:
        table_name = main["name"]
        r = list_by_col.get(c)
        if c in constants:
            rows.append({"column": c, "role": "Ignored: same value in every row", "conf": 90,
                         "why": "It holds the same value in every row (or is empty), so it "
                                "carries no information to design around.",
                         "evidence": f"{df[c].nunique(dropna=True)} distinct value(s) in {len(df):,} rows",
                         "table": "-"})
            continue
        if r and r["verdict"] == "list":
            t = next(t for t in design["tables"] if t.get("list") is r)
            rows.append({"column": c, "table": t["name"], "conf": r["score"],
                         "role": f"Holds a list: own table '{t['name']}', linked many-to-many to '{main['name']}'",
                         "why": (f"{r['share']:.0%} of the cells hold more than one item separated by "
                                 f"'{r['sep']}' (up to {r['max_items']}). A single cell should hold a single "
                                 f"fact, so each item gets its own row in a separate table linked to "
                                 f"{main['name']}. The items are reusable things: {r['repeat']:.0%} of them "
                                 f"appear in more than one row."),
                         "evidence": (f"{r['n_multi']:,} of {r['n_cells']:,} cells have 2+ items; "
                                      f"{r['items']:,} items, {r['distinct']:,} distinct; "
                                      f"{r['repeat']:.0%} of items recur; average item length "
                                      f"{r['avg_len']:.0f} characters. Score: {r['breakdown']}. "
                                      f"Example: {r['example']}")})
            continue

        parts = []   # (role, conf, why, evidence)
        if c in pk:
            if len(pk) == 1:
                why = (f"Every one of the {n:,} rows has a different {c} and none is empty, so it "
                       f"can point to exactly one row.")
            else:
                why = (f"Together, {' and '.join(pk)} are different for every row and none is empty, "
                       f"so the combination points to exactly one row.")
            if design["ties"] > 1:
                why += (f" {design['ties'] - 1} other column combination(s) of the same size also "
                        f"work, so this one was chosen mainly by its name. Please confirm.")
            parts.append(("Primary key" if len(pk) == 1 else "Part of the primary key",
                          design["pk_conf"], why, f"Key score: {design['pk_text']}"))
        if c in design["entities"]:
            t = design["entity_table"][c]
            deps = [d for d in t["cols"] if d != c]
            ev = "; ".join(f"{c} -> {d}: error {fd[(c, d)]['err']:.4f}, "
                           f"{fd[(c, d)]['per']:.1f} rows per value" for d in deps)
            fk_in = [x["name"] for x in design["tables"] if c in x["fk"]]
            role = f"Identifier of the '{t['name']}' table" + (
                f"; foreign key in {', '.join(repr(x) for x in fk_in)}" if fk_in else "")
            parts.append((role, t["conf"],
                          f"Whenever two rows share the same {c}, they also share {', '.join(deps)} "
                          f"{agree(max(fd[(c, d)]['err'] for d in deps))}. So these details are stored "
                          f"once in the {t['name']} table instead of being repeated on every row."
                          + equiv_note(c), ev))
        if c in design["owner"]:
            o = design["owner"][c]
            f = fd[(o, c)]
            tname = design["entity_table"][o]["name"]
            why = (f"Whenever two rows share the same {o}, they also share the same {c} "
                   f"{agree(f['err'])}. This suggests {c} may describe {tname}; domain confirmation is required, "
                   f"so it is stored once there instead of being repeated about {f['per']:.0f} times.")
            if design["owner_unc"][c]:
                why += (f" Only weak evidence, though: {c} has just {f['distinct_y']} different "
                        f"values, so a match like this can happen by chance. Please check it.")
            why += equiv_note(c)
            parts.append((f"Stored in '{tname}' (depends on {o})", f["conf"], why,
                          f"{o} -> {c}: error {f['err']:.4f}, {f['per']:.1f} rows per {o} value. "
                          f"Score: {f['text']}"))
        if not parts:
            base = design["pk_conf"] if design["pk_conf"] is not None else 40
            why = (f"No supported singleton dependency was selected for {c}, so it is provisionally retained with the row "
                   f"identified by {', '.join(pk) if pk else 'the row'}.")
            ev = "No dependency selected for placement within search limits."
            role = f"Attribute of '{main['name']}'"
            if c in design["ambiguous"]:
                best = max(fd[(x, c)]["conf"] for x in design["ambiguous"][c])
                base = min(base, 100 - best)
                why = (f"Several columns ({', '.join(design['ambiguous'][c])}) each seem to determine "
                       f"{c}, but every case is weak, so it stays with the main table.")
                ev = "; ".join(f"{x} -> {c}: error {fd[(x, c)]['err']:.4f}, confidence "
                               f"{fd[(x, c)]['conf']}%" for x in design["ambiguous"][c])
                role = f"Stays in '{main['name']}' (owner unclear)"
            if r and r["verdict"] == "possible":
                base = min(base, r["score"])
                why += (f" It may hold lists: {r['share']:.0%} of cells have several items "
                        f"separated by '{r['sep']}', but the evidence is mixed.")
                ev += f" | List check: {r['breakdown']}"
                role = f"Attribute of '{main['name']}' (possible list)"
            parts.append((role, base, why, ev))
        if c in dates:
            parts[0] = (parts[0][0], parts[0][1],
                        parts[0][2] + " It looks like a date stored as text; a DATE type would suit it.",
                        parts[0][3] + f" | {dates[c]:.0%} of sampled values parse as dates")
        null = float(prof.loc[c, "null_rate"]) if c in prof.index else 0
        confs = [p[1] for p in parts if p[1] is not None]
        why = " ".join(p[2] for p in parts)
        if null > 0.30:
            why += f" Note: {null:.0%} of its cells are empty."
        for t in design["tables"]:
            if c in t["cols"] and (c not in t["fk"] or t["kind"] == "main"):
                table_name = t["name"]
        rows.append({"column": c, "role": " + ".join(p[0] for p in parts),
                     "conf": min(confs) if confs else None, "why": why,
                     "evidence": " | ".join(p[3] for p in parts), "table": table_name})
    return rows


# ----------------------------------------------------- Chen diagram layout
def polar(cx, cy, r, deg):
    a = math.radians(deg)
    return cx + r * math.cos(a), cy + r * math.sin(a)


def build_info(design, findings):
    by_col = {f["column"]: f for f in findings}
    info = {}
    for i, t in enumerate(design["tables"]):
        t["id"] = f"t{i}"
    for t in design["tables"]:
        cols_info = [{"name": c, "conf": by_col[c]["conf"] if c in by_col else None,
                      "role": by_col[c]["role"] if c in by_col else ""} for c in t["cols"]]
        kind = {"main": "Main table", "relationship": "Relationship table (links entities)",
                "entity": "Table extracted from repeated details",
                "list": "Table for a list column"}[t["kind"]]
        if t["kind"] == "main":
            why = (f"This is the main table: one row per {t['name']}. Its primary key is "
                   f"{', '.join(t['pk']) or 'not available'}.")
        elif t["kind"] == "relationship":
            why = "Both key columns point to other tables, so this table records which rows are linked."
        elif t["kind"] == "entity":
            why = (f"{t['pk'][0]} decides the other columns here, so they are stored once per "
                   f"{t['pk'][0]} instead of on every row.")
        else:
            r = t["list"]
            why = (f"The '{r['column']}' column holds several items per cell, so each item gets its "
                   f"own row here and a link table records which {design['main']['name']} rows use it.")
        info[t["id"]] = {"title": t["name"], "tag": kind, "conf": t["conf"], "why": why,
                         "evidence": t["evidence"], "columns": cols_info}
        for c in t["cols"]:
            if c in by_col:
                f = by_col[c]
                info[f"{t['id']}::{c}"] = {"title": c, "tag": f["role"], "conf": f["conf"],
                                           "why": f["why"], "evidence": [f["evidence"]]}
    return info


def relationship_label(col):
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", str(col)).replace("_", " ")
    if words.lower() == "release date":
        return "RELEASED_ON"
    return "Has " + short(words, 22)


def chen_svg(design, findings):
    info = build_info(design, findings)
    tables = design["tables"]
    by_name = {t["name"]: t for t in tables}
    for t in tables:
        t["is_rel"] = t["kind"] == "relationship"
        t["attrs"] = list(dict.fromkeys(c for c in t["cols"] if c not in t["fk"])) if not t["is_rel"] else []
        t["w"] = max(100, 8 * len(t["name"]) + 44) if t["is_rel"] else max(92, 9 * len(t["name"]) + 28)
        t["h"] = t["w"] * 0.58 if t["is_rel"] else 46
        t["ow"] = [max(66, 7.6 * min(len(a), 22) + 26) for a in t["attrs"]]

    edges = []
    for k, rl in enumerate(design["rels"]):
        edges.append({"id": f"r{k}", "a": by_name[rl["parent"]], "b": by_name[rl["child"]], **rl})
    adj = {t["id"]: [] for t in tables}
    for e in edges:
        adj[e["a"]["id"]].append(e["b"]["id"])
        adj[e["b"]["id"]].append(e["a"]["id"])

    for t in tables:
        deg = len(adj[t["id"]])
        if t["attrs"]:
            total = sum(t["ow"]) + 14 * len(t["attrs"])
            t["r"] = max(t["w"] / 2 + max(t["ow"]) / 2 + 16,
                         total / (2 * math.pi) * (1.3 if deg else 1.0))
        else:
            t["r"] = t["w"] / 2 + 4

    root = next((t for t in tables if t["kind"] in ("main", "relationship")), tables[0])
    by_id = {t["id"]: t for t in tables}
    parent, order, seen = {root["id"]: None}, [root["id"]], {root["id"]}
    for nid in order:
        for m in adj[nid]:
            if m not in seen:
                seen.add(m)
                parent[m] = nid
                order.append(m)
    children = {nid: [m for m in order if parent.get(m) == nid] for nid in order}
    pos, angle_in, rel_angles = {root["id"]: (0.0, 0.0)}, {}, {nid: [] for nid in order}
    dist = {}
    for nid in order:
        ch = children[nid]
        if not ch:
            continue
        N, k = by_id[nid], len(ch)
        if parent[nid] is None:
            angles = [0] if k == 1 else ([180, 0] if k == 2 else [-90 + i * 360 / k for i in range(k)])
            need = sum(2 * by_id[m]["r"] + 60 for m in ch) / (2 * math.pi)
        else:
            th = angle_in[nid]
            step = max(38, max(math.degrees((2 * by_id[m]["r"] + 60) / (N["r"] + by_id[m]["r"] + 150))
                               for m in ch))
            angles = [th + (j - (k - 1) / 2) * step for j in range(k)]
            need = 0
        R = max(max(N["r"] + by_id[m]["r"] + 125 for m in ch), need)
        for m, a in zip(ch, angles):
            pos[m] = polar(*pos[nid], R, a)
            angle_in[m] = a
            dist[(nid, m)] = R
            rel_angles[nid].append(a)
            rel_angles[m].append(a + 180)

    # attribute positions
    attr_pos = {}
    for t in tables:
        n_attr = len(t["attrs"])
        if not n_attr:
            continue
        angs = sorted(a % 360 for a in rel_angles[t["id"]])
        if not angs:
            arcs = [(-90, 270)]
        elif len(angs) == 1:
            arcs = [(angs[0], angs[0] + 360)]
        else:
            arcs = [(angs[i], angs[i + 1] if i + 1 < len(angs) else angs[0] + 360)
                    for i in range(len(angs))]
        lens = [e - s for s, e in arcs]
        raw = [n_attr * L / sum(lens) for L in lens]
        cnt = [int(x) for x in raw]
        for i in sorted(range(len(raw)), key=lambda i: raw[i] - cnt[i], reverse=True)[: n_attr - sum(cnt)]:
            cnt[i] += 1
        slots = []
        for (s, e), c in zip(arcs, cnt):
            slots += [s + (e - s) * (j + 1) / (c + 1) for j in range(c)]
        cx, cy = pos[t["id"]]
        attr_pos[t["id"]] = [polar(cx, cy, t["r"], a) for a in slots]

    # bounds
    xs, ys = [], []
    for t in tables:
        x, y = pos[t["id"]]
        xs += [x - t["w"] / 2, x + t["w"] / 2]
        ys += [y - t["h"] / 2, y + t["h"] / 2]
        for (ax, ay), ow in zip(attr_pos.get(t["id"], []), t["ow"]):
            xs += [ax - ow / 2, ax + ow / 2]
            ys += [ay - 17, ay + 17]
    pad = 85
    minx, miny = min(xs) - pad, min(ys) - pad
    width, height = max(xs) + pad - minx, max(ys) + pad - miny

    def fx(x): return round(x - minx, 1)
    def fy(y): return round(y - miny, 1)

    out = [f'<svg id="chen" viewBox="0 0 {width:.0f} {height:.0f}" xmlns="http://www.w3.org/2000/svg" '
           f'role="img" aria-label="Chen style ER diagram">']

    # relationship edges
    used_card = {}
    for e in edges:
        A, B = e["a"], e["b"]
        (ax, ay), (bx, by) = pos[A["id"]], pos[B["id"]]
        rid = e["id"]
        direct = A["is_rel"] or B["is_rel"]
        if e["kind"] == "list":
            r = by_name[e["child"]]["list"]
            card_a, card_b = "M", "N"
            rinfo_why = (f"Many-to-many: one {A['name']} row can have several '{e['col']}' items, and one "
                         f"item can belong to many {A['name']} rows.")
            rinfo_ev = [r["breakdown"]]
            rconf = r["score"]
        else:
            card_a, card_b = ("M", "N") if direct else ("1", "N")
            rinfo_why = (f"One {A['name']} row can be linked to many {B['name']} rows through "
                         f"{e['col']}." if not direct else
                         f"The relationship table links its connected tables through {e['col']}.")
            ent = by_name[e["parent"]]
            rinfo_ev = list(ent["evidence"][:4]) + [
                "Both tables come from the same file, so every value matches by construction. "
                "A real foreign-key check needs the original separate tables."]
            rconf = ent["conf"]
        info[rid] = {"title": f"{A['name']} - {B['name']}", "tag": "Proposed relationship (semantic validation pending)",
                     "conf": rconf, "why": rinfo_why, "evidence": rinfo_ev}
        out.append(f'<g class="rel" data-r="{rid}">')
        if direct:
            dx, dy = bx - ax, by - ay
            L = math.hypot(dx, dy) or 1
            ux, uy = dx / L, dy / L
            out.append(f'<line class="edge" x1="{fx(ax)}" y1="{fy(ay)}" x2="{fx(bx)}" y2="{fy(by)}"/>')
            ent_node, sgn = (A, 1) if not A["is_rel"] else (B, -1)
            rel_node = B if sgn == 1 else A
            k = used_card.get(rel_node["id"], 0)
            used_card[rel_node["id"]] = k + 1
            c = "MNPQRS"[k % 6]            # M:N, or M:N:P for three-way relationships
            nx, ny = pos[ent_node["id"]]
            off = ent_node["w"] / 2 + 18
            tx, ty = nx + ux * sgn * off - uy * 12, ny + uy * sgn * off + ux * 12
            out.append(f'<text class="card" x="{fx(tx)}" y="{fy(ty)}">{c}</text>')
        else:
            if (A["id"], B["id"]) in dist:
                first, second, R = A, B, dist[(A["id"], B["id"])]
            else:
                first, second, R = B, A, dist[(B["id"], A["id"])]
            fxp, fyp = pos[first["id"]]
            sx, sy = pos[second["id"]]
            ddx, ddy = sx - fxp, sy - fyp
            LL = math.hypot(ddx, ddy) or 1
            ux, uy = ddx / LL, ddy / LL
            mid = first["r"] + (R - first["r"] - second["r"]) / 2
            mx, my = fxp + ux * mid, fyp + uy * mid
            label = relationship_label(e["col"])
            dw = max(96, 7.4 * len(label) + 34)
            dh = dw * 0.56
            out.append(f'<line class="edge" x1="{fx(fxp)}" y1="{fy(fyp)}" x2="{fx(sx)}" y2="{fy(sy)}"/>')
            out.append(f'<polygon class="relshape" points="{fx(mx)},{fy(my - dh / 2)} {fx(mx + dw / 2)},{fy(my)} '
                       f'{fx(mx)},{fy(my + dh / 2)} {fx(mx - dw / 2)},{fy(my)}"/>')
            out.append(f'<text class="rlabel" x="{fx(mx)}" y="{fy(my + 4)}">{html.escape(label)}</text>')
            ca, cb = (card_a, card_b) if first is A else (card_b, card_a)
            for node, sgn, c in ((first, 1, ca), (second, -1, cb)):
                nx, ny = pos[node["id"]]
                off = node["w"] / 2 + 20
                tx = nx + ux * sgn * off - uy * 12
                ty = ny + uy * sgn * off + ux * 12
                out.append(f'<text class="card" x="{fx(tx)}" y="{fy(ty)}">{c}</text>')
        out.append("</g>")

    # tables
    for t in tables:
        cx, cy = pos[t["id"]]
        cc = conf_class(t["conf"])
        out.append(f'<g class="tbl c-{cc}" data-t="{t["id"]}">')
        for (ax, ay) in attr_pos.get(t["id"], []):
            out.append(f'<line class="edge" x1="{fx(cx)}" y1="{fy(cy)}" x2="{fx(ax)}" y2="{fy(ay)}"/>')
        for a, (ax, ay), ow in zip(t["attrs"], attr_pos.get(t["id"], []), t["ow"]):
            f = next((q for q in findings if q["column"] == a), None)
            ac = conf_class(f["conf"] if f else None)
            key = "pk" if a in t["pk"] else ""
            out.append(f'<g class="attr c-{ac} {key}" data-t="{t["id"]}" data-c="{html.escape(a, True)}">'
                       f'<ellipse cx="{fx(ax)}" cy="{fy(ay)}" rx="{ow / 2:.1f}" ry="17"/>'
                       f'<text x="{fx(ax)}" y="{fy(ay + 4)}">{html.escape(short(a, 22))}</text></g>')
        if t["is_rel"]:
            w, h = t["w"], t["h"]
            out.append(f'<polygon class="relshape main" points="{fx(cx)},{fy(cy - h / 2)} {fx(cx + w / 2)},{fy(cy)} '
                       f'{fx(cx)},{fy(cy + h / 2)} {fx(cx - w / 2)},{fy(cy)}"/>')
            out.append(f'<text class="rlabel" x="{fx(cx)}" y="{fy(cy + 4)}">{html.escape(t["name"])}</text>')
        else:
            out.append(f'<rect class="ent" x="{fx(cx - t["w"] / 2)}" y="{fy(cy - 23)}" width="{t["w"]:.0f}" '
                       f'height="46" rx="4"/>')
            out.append(f'<text class="ename" x="{fx(cx)}" y="{fy(cy + 5)}">{html.escape(t["name"])}</text>')
        out.append("</g>")
    out.append("</svg>")
    return "\n".join(out), info


def physical_view(ctx, design):
    if ctx is None or not ctx['physical']['tables']: return design
    tables=[]; rels=[]
    for i,t in enumerate(ctx['physical']['tables']):
        tables.append(dict(name=t['name'],id='physical'+str(i),cols=t['columns'],pk=t['primary_key'],fk=[c for f in t['foreign_keys'] for c in f['columns']]))
        for f in t['foreign_keys']: rels.append(dict(parent=f['parent'],child=t['name'],col=', '.join(f['columns']),kind='fk'))
    return dict(tables=tables,rels=rels)

def crow_svg(design, findings, info):
    # Presentation only: use the exact existing proposed tables and relationships.
    tables = design['tables']
    by_col = {f['column']: f for f in findings}
    w = max(280, max((len(str(c))*8+85 for t in tables for c in t['cols']), default=280))
    gap = 100
    positions = {}
    y = 24
    for i,t in enumerate(tables):
        if i % 2 == 0 and i: y += max(65+len(q['cols'])*30 for q in tables[i-2:i])+gap
        positions[t['name']] = (24+(i%2)*(w+gap),y,t)
    height = max(y+65+len(t['cols'])*30 for x,y,t in positions.values())+24
    width = 2*w+gap+48 if len(tables)>1 else w+48
    out = [f'<svg id="crow" viewBox="0 0 {width} {height}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Crow foot diagram">']
    for i,r in enumerate(design['rels']):
        x,y,a=positions[r['parent']]; X,Y,b=positions[r['child']]
        ax=x+w/2; ay=y+42+len(a['cols'])*30; bx=X+w/2; by=Y
        if y==Y:
            ax=x+w if x<X else x; bx=X if x<X else X+w; ay=y+22; by=Y+22
        dx,dy=bx-ax,by-ay; L=math.hypot(dx,dy) or 1; ux,uy=dx/L,dy/L
        rid='crowrel'+str(i)
        info[rid]={'title':relationship_label(r['col'])+' · '+r['parent']+' — '+r['child'],'tag':'Proposed relationship','conf':None,'why':'Proposed by the original inference engine; participation and cardinality are not independently verified.','evidence':[str(r['col'])]}
        out.append(f'<g class="rel" data-r="{rid}"><path class="edge" d="M{ax} {ay} L{bx} {by}"/><path class="edge" d="M{bx} {by} L{bx-ux*15-uy*8} {by-uy*15+ux*8} M{bx} {by} L{bx-ux*15+uy*8} {by-uy*15-ux*8}"/>')
        if r['kind']=='list':
            out.append(f'<path class="edge" d="M{ax} {ay} L{ax+ux*15-uy*8} {ay+uy*15+ux*8} M{ax} {ay} L{ax+ux*15+uy*8} {ay+uy*15-ux*8}"/>')
        else:
            out.append(f'<path class="edge" d="M{ax+ux*10-uy*8} {ay+uy*10+ux*8} L{ax+ux*10+uy*8} {ay+uy*10-ux*8}"/>')
        out.append('</g>')
    for x,y,t in positions.values():
        tid=t['id']; info.setdefault(tid,dict(title=t['name'],tag='Physical table',conf=None,why='Generated from shared schema model.',evidence=[],columns=[dict(name=c,conf=None) for c in t['cols']])); h=42+30*len(t['cols']); out.append(f'<g class="tbl" data-t="{tid}"><rect class="ent" x="{x}" y="{y}" width="{w}" height="{h}" rx="8"/><rect class="crowhead" x="{x+1}" y="{y+1}" width="{w-2}" height="40" rx="7"/><text class="crowname" x="{x+14}" y="{y+26}">{html.escape(t['name'])}</text>')
        for i,c in enumerate(t['cols']):
            yy=y+42+i*30; role='/'.join(k for k,cols in [('PK',t['pk']),('FK',t['fk'])] if c in cols); f=by_col.get(c,{}); cc=conf_class(f.get('conf'))
            out.append(f'<g class="attr c-{cc}" data-t="{tid}" data-c="{html.escape(c,True)}"><rect class="crowrow" x="{x+2}" y="{yy}" width="{w-4}" height="29"/><text class="crowkey" x="{x+12}" y="{yy+19}">{role}</text><text class="crowfield" x="{x+65}" y="{yy+19}">{html.escape(c)}</text></g>')
        out.append('</g>')
    return ''.join(out)+'</svg>'


# ---------------------------------------------------------- HTML report
CSS = """
:root{--bg:#fff;--fg:#1f2937;--muted:#6b7280;--line:#e5e7eb;--head:#f3f4f6;--ent:#e0f2fe;--entl:#0369a1;
--attr:#f8fafc;--rel:#fef3c7;--rell:#b45309;--edge:#64748b;--hi:#16a34a;--mid:#d97706;--lo:#dc2626;
--glow:#22c55e;--tipbg:#111827;--tipfg:#f9fafb}
@media (prefers-color-scheme:dark){:root{--bg:#111827;--fg:#e5e7eb;--muted:#9ca3af;--line:#374151;--head:#1f2937;
--ent:#0c4a6e;--entl:#38bdf8;--attr:#1f2937;--rel:#78350f;--rell:#fbbf24;--edge:#94a3b8;--glow:#4ade80;
--tipbg:#f9fafb;--tipfg:#111827}}
*{box-sizing:border-box}
body{font-family:system-ui,Segoe UI,Arial,sans-serif;max-width:1150px;margin:2rem auto;padding:0 1rem;color:var(--fg);background:var(--bg)}
h1{margin:0 0 .2rem} h2{margin-top:2.2rem;border-bottom:1px solid var(--line);padding-bottom:.3rem}
table{border-collapse:collapse;width:100%;font-size:.88rem} th,td{border:1px solid var(--line);padding:.4rem .55rem;text-align:left;vertical-align:top}
th{background:var(--head)} .muted{color:var(--muted)} .small{font-size:.82rem}
.box{background:var(--head);border-radius:8px;padding:.7rem 1rem;margin:.6rem 0}
.note{background:#fef3c744;border-left:4px solid var(--mid);padding:.5rem .8rem;margin:.4rem 0;border-radius:4px}
.cards{display:flex;gap:.8rem;flex-wrap:wrap;margin:.8rem 0}
.cardx{flex:1;min-width:170px;border:1px solid var(--line);border-radius:10px;padding:.7rem 1rem}
.cardx b{font-size:1.4rem;display:block}
.conf{white-space:nowrap;min-width:90px} .conf b{display:block}
.bar{height:6px;background:var(--line);border-radius:3px;margin-top:4px;overflow:hidden}
.bar span{display:block;height:100%} .hi .bar span{background:var(--hi)} .mid .bar span{background:var(--mid)}
.lo .bar span{background:var(--lo)} .hi b{color:var(--hi)} .mid b{color:var(--mid)} .lo b{color:var(--lo)}
.diagram{border:1px solid var(--line);border-radius:10px;padding:.5rem;overflow:auto}
#chen{width:100%;height:auto;max-height:85vh;display:block}
#chen .edge{stroke:var(--edge);stroke-width:1.4;fill:none}
#chen .ent{fill:var(--ent);stroke:var(--entl);stroke-width:2.2}
#chen .ename{font:700 14px system-ui,Arial,sans-serif;fill:var(--fg);text-anchor:middle}
#chen .attr ellipse{fill:var(--attr);stroke:var(--edge);stroke-width:1.5}
#chen .attr text{font:12.5px system-ui,Arial,sans-serif;fill:var(--fg);text-anchor:middle}
#chen .attr.pk text{text-decoration:underline;font-weight:700}
#chen .relshape{fill:var(--rel);stroke:var(--rell);stroke-width:2}
#chen .rlabel{font:12px system-ui,Arial,sans-serif;fill:var(--fg);text-anchor:middle}
#chen .card{font:700 13px system-ui,Arial,sans-serif;fill:var(--rell);text-anchor:middle}
#chen .c-hi .ent,#chen .c-hi.attr ellipse{stroke:var(--hi)} #chen .c-mid .ent,#chen .c-mid.attr ellipse{stroke:var(--mid)}
#chen .c-lo .ent,#chen .c-lo.attr ellipse{stroke:var(--lo)}
#chen .tbl,#chen .rel{transition:filter .15s;cursor:help}
#chen .glow{filter:drop-shadow(0 0 6px var(--glow)) drop-shadow(0 0 12px var(--glow))}
#chen .attr.hot ellipse{stroke-width:3.2;stroke:var(--glow)}
#tip{position:fixed;display:none;max-width:min(400px,calc(100vw - 16px));max-height:80vh;overflow:auto;background:var(--tipbg);color:var(--tipfg);
padding:.7rem .9rem;border-radius:10px;font-size:.83rem;line-height:1.35;box-shadow:0 8px 28px #0006;z-index:10;pointer-events:none}
#tip .t{font-weight:700;font-size:.98rem} #tip .g{opacity:.75;margin-bottom:.4rem} #tip h4{margin:.55rem 0 .15rem;font-size:.78rem;text-transform:uppercase;opacity:.7}
#tip ul{margin:.1rem 0;padding-left:1.1rem} #tip .cb{height:7px;border-radius:4px;background:#8885;margin:.3rem 0}
#tip .cb span{display:block;height:100%;border-radius:4px} #tip table{font-size:.78rem;background:transparent;color:var(--tipfg)} #tip td,#tip th{border-color:#8884;padding:.25rem .35rem;background:transparent;color:var(--tipfg)}
.legend span{margin-right:1.2rem} details{margin:.5rem 0} summary{cursor:pointer}

:root{--bg:#EDECDB;--fg:#203f42;--muted:#52676a;--line:#A7BCBD;--head:#dce9e6;--ent:#6BB1AD;--entl:#397d79;--attr:#fffef8;--rel:#E5A9A9;--rell:#91465b;--edge:#66898b;--hi:#28746d;--mid:#956020;--lo:#a13d58;--glow:#6BB1AD;--tipbg:#203f42;--tipfg:#fffef8}
body{max-width:1250px;padding:0 24px} h1{font-family:Georgia,serif;font-size:2.6rem;font-weight:400} h2{font-size:1.25rem} .cardx,.diagram,table{background:#fffef8} th,td{padding:.7rem;line-height:1.5} .cardx{padding:1rem} .diagram{padding:1rem} .switch{display:flex;gap:8px;margin:12px 0} button{font:inherit;color:var(--fg);background:#fffef8;border:1px solid var(--line);border-radius:8px;padding:9px 16px;cursor:pointer} button[aria-pressed=true]{background:#6BB1AD;border-color:#397d79} #crow{display:none;width:100%;height:auto;max-height:85vh} #crow .ent{fill:#fffef8;stroke:#6BB1AD;stroke-width:1.5} #crow .crowhead{fill:#6BB1AD} #crow .crowname{font:bold 15px system-ui;fill:#203f42} #crow .crowrow{fill:#fffef8;stroke:#EDECDB} #crow .crowfield{font:13px system-ui;fill:#203f42} #crow .crowkey{font:bold 11px system-ui;fill:#91465b} #crow .edge{stroke:#66898b;stroke-width:2;fill:none} #crow .attr.hot .crowrow{fill:#E5A9A9} #crow .tbl,#crow .rel{cursor:help} #chen .glow{filter:none} #chen .attr.hot ellipse{fill:#E5A9A9} @media(max-width:700px){body{padding:0 12px} table{display:block;overflow:auto}}

"""

JS = """
const tip=document.getElementById('tip');
let cur=null,grp=null,hot=null;
const col=c=>c==null?'#888':(c>=75?'#16a34a':(c>=45?'#d97706':'#dc2626'));
const el=(t,c,x)=>{const e=document.createElement(t);if(c)e.className=c;if(x!==undefined)e.textContent=x;return e};
function build(d){
  tip.replaceChildren(el('div','t',d.title));
  if(d.tag)tip.append(el('div','g',d.tag));
  if(d.conf!=null){tip.append(el('div','',`Confidence: ${d.conf}%`));
    const b=el('div','cb'),s=el('span');s.style.width=d.conf+'%';s.style.background=col(d.conf);b.append(s);tip.append(b);}
  if(d.why){tip.append(el('h4','','Why'));tip.append(el('div','',d.why));}
  if(d.evidence&&d.evidence.length){tip.append(el('h4','','Evidence collected'));
    const u=el('ul');d.evidence.forEach(x=>u.append(el('li','',x)));tip.append(u);}
  if(d.columns&&d.columns.length){tip.append(el('h4','','Columns'));
    const t=el('table');d.columns.forEach(c=>{const r=el('tr');r.append(el('td','',c.name),el('td','',c.conf==null?'-':c.conf+'%'));t.append(r)});tip.append(t);}
}
function place(x,y){tip.style.display='block';let l=x+18,t=y+18;
  if(l+tip.offsetWidth>innerWidth-8)l=x-tip.offsetWidth-18;
  if(t+tip.offsetHeight>innerHeight-8)t=Math.max(8,innerHeight-tip.offsetHeight-8);
  tip.style.left=Math.max(8,l)+'px';tip.style.top=t+'px';}
function keyOf(e){const a=e.closest('.attr');if(a)return a.dataset.t+'::'+a.dataset.c;
  const t=e.closest('.tbl');if(t)return t.dataset.t;const r=e.closest('.rel');return r?r.dataset.r:null;}
for(const svg of document.querySelectorAll('#chen,#crow')) {
svg.addEventListener('mousemove',ev=>{
  const g=ev.target.closest('.tbl,.rel'),a=ev.target.closest('.attr'),k=keyOf(ev.target);
  if(g!==grp){grp&&grp.classList.remove('glow');g&&g.classList.add('glow');grp=g;}
  if(a!==hot){hot&&hot.classList.remove('hot');a&&a.classList.add('hot');hot=a;}
  if(!k||!INFO[k]){tip.style.display='none';cur=null;return;}
  if(k!==cur){build(INFO[k]);cur=k;}
  place(ev.clientX,ev.clientY);});
svg.addEventListener('mouseleave',()=>{tip.style.display='none';cur=null;
  grp&&grp.classList.remove('glow');hot&&hot.classList.remove('hot');grp=hot=null;});
}
for(const b of document.querySelectorAll("[data-view]")) b.addEventListener("click",()=>{for(const v of ["chen","crow"]) document.getElementById(v).style.display=v===b.dataset.view?"block":"none";for(const q of document.querySelectorAll("[data-view]")) q.setAttribute("aria-pressed",String(q===b));tip.style.display="none";});
"""


def esc(x):
    return html.escape(str(x))


def conf_cell(c):
    if c is None:
        return '<td class="conf muted">n/a</td>'
    return (f'<td class="conf {conf_class(c)}"><b>{c}%</b>'
            f'<div class="bar"><span style="width:{c}%"></span></div></td>')


def table_html(heads, rows):
    h = "<tr>" + "".join(f"<th>{esc(x)}</th>" for x in heads) + "</tr>"
    return "<table>" + h + "".join("<tr>" + "".join(c if c.startswith("<td") else f"<td>{esc(c)}</td>"
                                                    for c in r) + "</tr>" for r in rows) + "</table>"


def build_report(file_name, df_full, res, design, findings, lists, svg, info, notes, physical=None, ctx=None):
    weak = sum(1 for f in findings if f["conf"] is not None and f["conf"] < 45)
    list_n = sum(1 for r in lists if r["verdict"] == "list")
    pk_txt = ", ".join(design["pk"]) if design["pk"] else "none found"
    p = [f"<h1>SchemaLens report</h1><p>File: <b>{esc(file_name)}</b> &mdash; {len(df_full):,} rows, "
         f"{len(df_full.columns)} columns</p>",
         '<p class="muted small"><i>This is a proposed design with the evidence behind it. It is not '
         "guaranteed to match the original database design.</i></p>",
         '<div class="cards">'
         f'<div class="cardx"><b>{len(design["tables"])}</b>conceptual tables proposed</div>'
         f'<div class="cardx"><b>{esc(pk_txt)}</b>primary key'
         + (f" ({design['pk_conf']}% confidence)" if design["pk_conf"] is not None else "") + "</div>"
         f'<div class="cardx"><b>{list_n}</b>list column(s) split into own tables</div>'
         f'<div class="cardx"><b>{weak}</b>column(s) with weak evidence (&lt;45%)</div></div>',
         '<div class="box small"><b>How to read confidence.</b> It is a rule-based evidence score, not a '
         "calibrated probability: points are earned for things the data can show (no violations, enough "
         "rows, items that repeat, no equally good rival keys). <b>75% or more</b> = strong evidence, "
         "<b>45&ndash;74%</b> = some evidence, worth a quick check, <b>below 45%</b> = weak. The score never "
         "goes above 95%, because data alone cannot prove what the designer intended. The scoring rules "
         "are in the Excel file.</div>"]
    if notes:
        p.append("<h2>Notes and warnings</h2>")
        p += [f'<div class="note">{esc(n)}</div>' for n in notes]

    p.append("<h2>ER diagram</h2><div class='switch'><button data-view='chen' aria-pressed='true'>Chen notation</button><button data-view='crow' aria-pressed='false'>Crow’s Foot</button></div>")
    p.append('<p class="legend small"><span>rectangle = table</span><span>oval = column '
             "(underlined = primary key)</span><span>diamond = relationship</span>"
             "<span>1 / N / M = how many rows can be linked</span><span>outline colour = confidence "
             "(green strong, amber some, red weak)</span></p>")
    p.append('<p class="small"><b>Hover over a table, column or relationship</b> to make it glow and see '
             "why it was proposed and the evidence behind it.</p>")
    p.append(f'<div class="diagram">{svg}{crow_svg(physical_view(ctx, design), findings, info)}</div><div id="tip"></div>')

    p.append("<h2>Column findings: confidence, reason and evidence</h2>")
    p.append(table_html(["Column", "Decision", "Confidence", "Why (in plain language)", "Evidence collected"],
                        [[f["column"], f["role"], conf_cell(f["conf"]), f["why"], f["evidence"]]
                         for f in findings]))

    p.append("<h2>Proposed conceptual tables</h2>")
    p.append(table_html(["Table", "Type", "Primary key", "Foreign keys", "Columns", "Confidence"],
                        [[t["name"], {"main": "main", "relationship": "relationship", "entity": "extracted",
                                      "list": "list items"}[t["kind"]], ", ".join(t["pk"]) or "none",
                          ", ".join(t["fk"]) or "-", ", ".join(t["cols"]), conf_cell(t["conf"])]
                         for t in design["tables"]]))
    link = [(design["main"]["name"], t["name"], t["list"]["column"]) for t in design["tables"]
            if t["kind"] == "list"]
    if link:
        p.append('<p class="small muted">Conceptual list links (physical tables shown below): '
                 + ", ".join(f"{esc(a)}_{esc(b)} ({esc(a)} key + {esc(c)})" for a, b, c in link) + ".</p>")

    if lists:
        p.append("<h2>Columns checked for lists in one cell</h2>")
        names = {"list": "List: split into link table", "possible": "Possible list: check manually",
                 "no": "Not a list"}
        p.append(table_html(["Column", "Cells with 2+ items", "Items that recur", "Avg item length",
                             "Confidence", "Verdict"],
                            [[r["column"], f"{r['n_multi']:,} of {r['n_cells']:,} ({r['share']:.0%})",
                              f"{r['repeat']:.0%}", f"{r['avg_len']:.0f} chars",
                              conf_cell(r["score"] if r["passes"] else None),
                              names[r["verdict"]] + ("" if r["passes"] else f" ({r['reason']})")]
                             for r in lists]))

    p.append("<h2>Formal normalization audit</h2>")
    p.append('<p class="small">Conditional on statistically supported, full-data exact dependencies only. Observed keys are not assumed to be business constraints. List-valued attributes and 1NF are outside this audit. No semantic validation has been performed.</p>')
    from normalization import report as normalization_report
    audit = normalization_report(list(res["profile"]["column"]), res, design)
    def verdict(v): return "Not verified (budget limit)" if v is None else "Yes" if v else "No"
    p.append('<details open><summary>Assumptions and mathematical checks</summary>')
    p.append(table_html(["Assumed determinant", "Dependent attribute"], [[", ".join(sorted(x)) or "(empty)", y] for x,y in audit["fds"]]))
    p.append('<p>Minimal cover: '+esc('; '.join(', '.join(sorted(x))+' → '+y for x,y in audit['cover']) or 'No supported dependencies')+'</p>')
    for label, check in [("Current proposed layout",audit['legacy_check']), ("Formal 3NF synthesis alternative",audit['alternative_check'])]:
        p.append('<h3>'+esc(label)+'</h3>')
        p.append(table_html(["Check", "Result"], [["Attribute coverage",verdict(check['coverage'])],["Lossless join (tableau chase)",verdict(check['lossless'])],["Dependency preservation (projected closures)",verdict(check['preserved'])]]))
        if check.get('lost'): p.append('<p>Unpreserved: '+esc(str(check['lost']))+'</p>')
        if check['forms']:
            p.append(table_html(["Relation attributes","Formal keys under assumptions","2NF FD test","3NF FD test","BCNF FD test","BCNF violation examples"], [[', '.join(f['attributes']),str(f['keys']),verdict(f['second']),verdict(f['third']),verdict(f['bcnf']),str(f['violations'])] for f in check['forms']]))
        else: p.append('<p>Normal-form checks not completed.</p>')
    p.append('<p>Alternative relations: '+esc('; '.join(', '.join(sorted(r)) for r in audit['alternative']))+'. This alternative does not replace the current diagram.</p></details>')

    from normalization import bcnf_decompose, verify
    b = bcnf_decompose(list(res["profile"]["column"]), audit["fds"])
    p.append("<h2>BCNF alternative</h2><p>Conditional FD-only decomposition; existing diagrams are unchanged.</p>")
    p.append(table_html(["Original relation", "Determinant", "Determined attributes", "First relation", "Second relation"], [[", ".join(v) for v in step] for step in b["steps"]]))
    p.append('<p>Relations: '+esc(str([sorted(r) for r in b['relations']]))+'</p>')
    if b['complete']:
        v = verify(list(res["profile"]["column"]), b['relations'], audit['fds'])
        p.append(table_html(["Check", "Result"], [["Lossless join",verdict(v['lossless'])],["Dependency preservation",verdict(v['preserved'])],["BCNF FD check",verdict(all(f['bcnf'] for f in v['forms']) if v['forms'] else None)]]))
        if v.get('lost'): p.append('<p>Lost dependencies: '+esc(str(v['lost']))+'</p>')
    else: p.append('<p>Incomplete: computational budget reached.</p>')
    if physical is None:
        from physical import migrate
        physical = migrate(df_full, design)
    sql = physical
    if ctx is not None:
        p.append('<h2>Conditional physical normal-form audit</h2><p>Assumes proposed keys and local exact observed FDs; not a complete list normalization audit.</p>')
        p.append(table_html(['Table','2NF','3NF','BCNF'],[[a['table']]+[verdict(all(f[k] for f in a['check']['forms']) if a['check']['forms'] else None) for k in ('second','third','bcnf')] for a in ctx['physical_audit']]))
        p.append('<h2>Anomaly findings</h2>')
        p.append(table_html(['Kind','Columns','Evidence'],[[a['kind'],str(a['columns']),str(a)] for a in ctx['anomaly']['findings']]))
    p.append('<h2>SQL generation and validation</h2><p>'+esc(sql['status'])+'</p>')
    p.append(table_html(["Physical table", "Primary key", "Foreign keys", "Columns"], [[t["name"], ", ".join(t["primary_key"]), str(t["foreign_keys"]), ", ".join(t["columns"])] for t in sql["tables"]]))
    p.append("<p>Chen is conceptual; Crow’s Foot uses physical tables when migration succeeds, otherwise shows the provisional conceptual layout. Passed means loaded-value reconstruction and SQL replay passed.</p>")
    p.append(table_html(["Table", "Inserted physical rows", "Insertion"],[[t["name"],str(t["row_count"]),"Inserted"] for t in sql["tables"]]))
    for note in sql['notes']: p.append('<p>'+esc(note)+'</p>')
    p.append('<p>Editable SQL draft. Changes do not modify the inferred schema or the original validation above. Download and validate the edited file separately.</p>')
    p.append('<textarea id="sql-draft" aria-label="Editable SQLite SQL" spellcheck="false" style="width:100%;box-sizing:border-box;min-height:260px;font:inherit;font-family:monospace;background:inherit;color:inherit;border:1px solid #A7BCBD;padding:12px">'+esc(sql['sql'])+'</textarea>')
    p.append('''<p><button type="button" onclick="document.getElementById('sql-draft').value=document.getElementById('sql-draft').defaultValue">Reset SQL</button> <button type="button" onclick="const u=URL.createObjectURL(new Blob([document.getElementById('sql-draft').value],{type:'text/plain'}));const a=document.createElement('a');a.href=u;a.download='schemalens_edited.sql';a.click();setTimeout(()=>URL.revokeObjectURL(u),1000)">Download edited SQL</button></p><p>Validate locally: <code>python sql_editor.py path/to/schemalens_edited.sql</code></p>''')

    if ctx is not None:
        p.append("<h2>Physical normalization audit</h2><p>Conditional on proposed keys and local observed exact FDs; not a full list normalization proof.</p>")
        p.append(table_html(["Table","Assumed FDs","BCNF"], [[a["table"],str(a["assumptions"]),str(all(f["bcnf"] for f in a["check"]["forms"])) if a["check"]["forms"] else "Not verified"] for a in ctx["physical_audit"]]))
        p.append("<h2>Anomaly evidence</h2><details><summary>Show diagnostic results</summary><pre>"+esc(json.dumps(ctx["anomaly"],indent=2,default=str))+"</pre></details>")
    p.append("<h2>Raw evidence from the analysis</h2><details><summary>Show evidence log</summary>")
    p.append(table_html(["Rating", "Claim", "Numbers"],
                        [[e["rating"], e["claim"], e["numbers"]] for e in res["evidence"]]))
    p.append("</details>")
    return (f"<!doctype html><html lang='en'><head><meta charset='utf-8'><title>SchemaLens report</title>"
            f"<meta name='viewport' content='width=device-width, initial-scale=1'><style>{CSS}</style></head>"
            f"<body>{''.join(p)}<script>const INFO={json.dumps(info).replace('</', '<\\/')};{JS}</script></body></html>")


# ----------------------------------------------------------- Excel export
def write_xlsx(path, file_name, df_full, res, design, findings, lists, notes):
    from openpyxl import Workbook
    from openpyxl.formatting.rule import CellIsRule
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    F = "Arial"
    body, bold = Font(name=F, size=10), Font(name=F, size=10, bold=True)
    hfont = Font(name=F, size=10, bold=True, color="FFFFFF")
    hfill = PatternFill("solid", fgColor="1F4E78")
    thin = Side(style="thin", color="BFBFBF")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    wrap = Alignment(wrap_text=True, vertical="top")
    yellow = PatternFill("solid", fgColor="FFFF00")

    wb = Workbook()

    def sheet(title, first=False):
        ws = wb.active if first else wb.create_sheet()
        ws.title = title
        return ws

    def head(ws, row, labels):
        for j, h in enumerate(labels, 1):
            c = ws.cell(row, j, h)
            c.font, c.fill, c.border, c.alignment = hfont, hfill, box, wrap

    def put(ws, row, values, fmts=None):
        for j, v in enumerate(values, 1):
            c = ws.cell(row, j, v)
            c.font, c.border, c.alignment = body, box, wrap
            if fmts and fmts.get(j):
                c.number_format = fmts[j]

    def title(ws, text, sub):
        ws["A1"] = text
        ws["A1"].font = Font(name=F, size=14, bold=True)
        ws["A2"] = sub
        ws["A2"].font = Font(name=F, size=9, italic=True)

    # 1 Column findings
    ws = sheet("Column findings", first=True)
    title(ws, "Column findings: confidence, reason and evidence",
          f"Source: {file_name} ({len(df_full):,} rows). Confidence is a rule-based evidence score "
          f"(see 'Scoring rules'), shown as a percentage; it never exceeds 95%.")
    head(ws, 4, ["Column", "Decision", "Confidence", "Why (plain language)", "Evidence collected", "Table"])
    for i, f in enumerate(findings):
        put(ws, 5 + i, [f["column"], f["role"], None if f["conf"] is None else f["conf"] / 100,
                        f["why"], f["evidence"], f["table"]], {3: "0%"})
    last = 4 + len(findings)
    for col, w in zip("ABCDEF", [22, 34, 12, 70, 70, 16]):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A5"
    rng = f"C5:C{max(last, 5)}"
    ws.conditional_formatting.add(rng, CellIsRule(operator="greaterThanOrEqual", formula=["0.75"],
                                                  fill=PatternFill("solid", bgColor="C6EFCE")))
    ws.conditional_formatting.add(rng, CellIsRule(operator="between", formula=["0.45", "0.7499"],
                                                  fill=PatternFill("solid", bgColor="FFEB9C")))
    ws.conditional_formatting.add(rng, CellIsRule(operator="lessThan", formula=["0.45"],
                                                  fill=PatternFill("solid", bgColor="FFC7CE")))

    # 2 Multi-value columns
    wl = sheet("Multi-value columns")
    title(wl, "Which columns hold several values in one cell?",
          "Counts come from the data; shares and verdicts are formulas. Change the yellow thresholds "
          "and the verdicts update.")
    wl["A4"], wl["A5"] = "Strong threshold (split into a link table)", "Possible threshold (flag only)"
    wl["B4"], wl["B5"] = CFG["list_strong"] / 100, CFG["list_possible"] / 100
    for r in (4, 5):
        wl.cell(r, 1).font = body
        c = wl.cell(r, 2)
        c.font, c.fill, c.number_format = body, yellow, "0%"
    head(wl, 7, ["Column", "Separator", "Cells with a value", "Cells with 2+ items", "Share multi-valued",
                 "Total items", "Distinct items", "Items that recur", "Avg item length (chars)",
                 "Passes checks?", "Confidence", "Verdict", "Reason if not a list"])
    if lists:
        for i, r in enumerate(lists):
            row = 8 + i
            put(wl, row, [r["column"], r["sep"], r["n_cells"], r["n_multi"], f"=D{row}/C{row}",
                          r["items"], r["distinct"], r["repeat"], round(r["avg_len"], 1),
                          "Yes" if r["passes"] else "No", (r["score"] / 100 if r["passes"] else None),
                          f'=IF(J{row}="No","Not a list",IF(K{row}>=$B$4,"List: split into link table",'
                          f'IF(K{row}>=$B$5,"Possible list: check manually","Not a list")))',
                          r["reason"]],
                {3: "#,##0", 4: "#,##0", 5: "0%", 6: "#,##0", 7: "#,##0", 8: "0%", 11: "0%"})
    else:
        wl["A8"] = "No text column looked like it holds several items in one cell."
        wl["A8"].font = body
    for col, w in zip("ABCDEFGHIJKLM", [18, 10, 12, 12, 12, 11, 11, 11, 13, 10, 11, 30, 60]):
        wl.column_dimensions[col].width = w

    # 3 Findings narrative
    wf = sheet("Findings")
    title(wf, "What SchemaLens found", f"Generated from {file_name}.")
    head(wf, 4, ["Topic", "Detail"])
    names = ", ".join(f"{t['name']} ({t['kind']})" for t in design["tables"])
    n_list = sum(1 for r in lists if r["verdict"] == "list")
    rows = [
        ("Proposed tables", f"{len(design['tables'])} tables: {names}."),
        ("Primary key", (f"{', '.join(design['pk'])} with {design['pk_conf']}% confidence. "
                         + (f"{design['ties'] - 1} equally small alternative(s) exist, so this choice "
                            f"rests partly on naming." if design["ties"] > 1 else
                            "No equally small rival was found.")) if design["pk"]
         else "No column or pair of columns is unique, so no primary key was proposed."),
        ("Lists in one cell", f"{n_list} column(s) were split into their own tables. See the "
                              f"'Multi-value columns' sheet for every column that was checked."),
        ("Columns analysed", "=COUNTA('Column findings'!A5:A%d)" % max(last, 5)),
        ("Columns with weak evidence (<45%)", "=COUNTIF('Column findings'!C5:C%d,\"<0.45\")" % max(last, 5)),
    ]
    rows += [("Warning", n) for n in notes]
    rows += [("Limit", "The proposal comes from the data only. Several different designs can produce the "
                       "same spreadsheet, so treat this as a well-evidenced starting point, not a "
                       "guaranteed recovery of the original design."),
             ("Limit", "Both sides of each foreign key come from the same file, so every value matches "
                       "by construction. A real foreign-key check needs the original separate tables.")]
    for i, (a, b) in enumerate(rows):
        put(wf, 5 + i, [a, b])
        wf.cell(5 + i, 1).font = bold
    wf.column_dimensions["A"].width = 34
    wf.column_dimensions["B"].width = 110

    # 4 Proposed tables
    wt = sheet("Proposed tables")
    title(wt, "Proposed tables", "Primary keys, foreign keys and columns of each proposed table.")
    head(wt, 4, ["Table", "Type", "Primary key", "Foreign keys", "Columns", "Confidence", "Evidence"])
    for i, t in enumerate(design["tables"]):
        put(wt, 5 + i, [t["name"], t["kind"], ", ".join(t["pk"]) or "none", ", ".join(t["fk"]) or "-",
                        ", ".join(t["cols"]), None if t["conf"] is None else t["conf"] / 100,
                        " | ".join(t["evidence"])], {6: "0%"})
    for col, w in zip("ABCDEFG", [20, 14, 18, 18, 60, 12, 70]):
        wt.column_dimensions[col].width = w

    # 5 Evidence log
    we = sheet("Evidence log")
    title(we, "Raw evidence from the analysis", "One line per claim the analysis made.")
    head(we, 4, ["Rating", "Claim", "Numbers"])
    for i, e in enumerate(res["evidence"]):
        put(we, 5 + i, [e["rating"], e["claim"], e["numbers"]])
    for col, w in zip("ABC", [42, 60, 60]):
        we.column_dimensions[col].width = w

    # 6 Scoring rules
    wr = sheet("Scoring rules")
    title(wr, "How the confidence percentages are computed",
          "Rule-based scorecards, not calibrated probabilities. Every score is capped at 95%.")
    head(wr, 4, ["Claim type", "Component", "Max points", "What earns the points"])
    rules = [
        ("Primary key", "Unique and complete", 40, "No duplicate and no empty values in the key columns."),
        ("Primary key", "Enough rows", 15, "Scaled by rows / (rows + 20): small files earn less."),
        ("Primary key", "No equally small rival keys", 25, "25 divided by the number of keys of the same size."),
        ("Primary key", "ID-like name", 20, "All key columns end in id, key or code (half for some)."),
        ("Dependency (A determines B)", "No violations", 45, "Full points at 0% exceptions, none at 5% or more."),
        ("Dependency (A determines B)", "Determinant repeats", 25, "Rows per A value: 1 earns nothing, 5 or more earns all."),
        ("Dependency (A determines B)", "Target has variety", 15, "B has 5 or more distinct values (a 2-value column matches by chance)."),
        ("Dependency (A determines B)", "Enough rows", 15, "Same rows / (rows + 20) scaling."),
        ("Dependency (A determines B)", "Cap if flagged weak", 45, "A dependency the checker flagged as weak can never exceed 45%."),
        ("List column", "Cells with several items", 25, "Full points when 10% or more of the cells hold 2+ items."),
        ("List column", "Items recur across rows", 45, "Full points when 30% or more of the items appear in 2+ rows."),
        ("List column", "Short items", 15, "Items of 30 characters or fewer; none at 80 or more."),
        ("List column", "Enough rows", 15, "Same rows / (rows + 20) scaling."),
        ("List column", "Gates", 0, "Not a list if every cell has the same number of pieces (fixed format), "
                                    "if fewer than 1% of cells have 2+ items, or if fewer than 10% of items recur."),
    ]
    for i, r in enumerate(rules):
        put(wr, 5 + i, list(r))
    for col, w in zip("ABCD", [28, 28, 11, 90]):
        wr.column_dimensions[col].width = w
    wr.cell(6 + len(rules), 1, "The point values and thresholds are illustrative choices "
                               "(settings at the top of schemalens_app.py). Change them only for a "
                               "written reason, then re-run every dataset you have tested.").font = \
        Font(name=F, size=9, italic=True)

    wb.save(path)


# --------------------------------------------------------------------- main
def run(path, open_browser=True):
    print("Reading:", path)
    df = load(path)
    print(f"{len(df):,} rows, {len(df.columns)} columns. Analysing...")
    constants = []  # retain constant attributes in the proposed schema
    df_use = df
    dates = date_columns(df_use)
    lists = detect_lists(df_use, dates)
    list_cols = [r["column"] for r in lists if r["verdict"] == "list"]
    df_an = df_use.drop(columns=list_cols)
    if df_an.shape[1] < 2:
        print("Need at least two non-list columns to analyse.")
        return None

    from backend import prepare
    ctx = prepare(df)
    lists, res, design, flags, physical, findings = (ctx[k] for k in ("lists","res","design","representation_flags","physical","findings"))
    svg, info = chen_svg(design, findings)
    from robustness import quality_notes
    notes = quality_notes(df) + res["notes"] + design["notes"] + ["Entity and relationship names are suggested display labels. Statistical decompositions remain provisional until domain confirmation; see the conditional formal audit below."]

    notes += [f"Deferred {f['lhs']} → {f['rhs']}: {f['reason']}" for f in flags]
    out_dir = Path(__file__).resolve().parent / "output"
    out_dir.mkdir(exist_ok=True)
    stem = Path(path).stem + "_schemalens"
    html_path = out_dir / (stem + ".html")
    html_path.write_text(build_report(Path(path).name, df, res, design, findings, lists, svg, info, notes, physical, ctx),
                         encoding="utf-8")

    sql = physical
    from backend import public
    payload = public(ctx)
    payload["physical"] = {k:v for k,v in physical.items() if k not in ("sql","migration")}
    (out_dir / (stem + ".json")).write_text(json.dumps(payload, default=str, indent=2, allow_nan=False), encoding="utf-8")
    (out_dir / (stem + ".migration.sql")).write_text(sql["migration"], encoding="utf-8")
    sql_path = out_dir / (stem + ".sql")
    sql_path.write_text("-- Validation: " + sql['status'].replace("\n", " ") + "\n" + sql['sql'], encoding="utf-8")
    print("SQL saved:", sql_path, sql['status'])

    print("\nProposed tables:")
    for t in design["tables"]:
        print(f"  {t['name']} [{t['kind']}] PK={t['pk']} FK={t['fk']} confidence="
              + ("n/a" if t["conf"] is None else f"{t['conf']}%"))
    for n in notes:
        print("  note:", n)
    print("\nReport saved:", html_path)
    try:
        xlsx_path = out_dir / (stem + ".xlsx")
        write_xlsx(xlsx_path, Path(path).name, df, res, design, findings, lists, notes)
        print("Excel saved: ", xlsx_path)
    except ImportError:
        print("(For the Excel file, run:  pip install openpyxl)")
    if open_browser:
        webbrowser.open(html_path.as_uri())
    return html_path


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    path = args[0] if args else pick_file()
    if not path:
        print("No file chosen.")
        return
    run(path, open_browser="--no-browser" not in sys.argv)


if __name__ == "__main__":
    main()