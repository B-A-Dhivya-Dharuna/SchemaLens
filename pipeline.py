import sys
import pandas as pd
from core import (profile, candidate_keys, discover_fds_approx,
                  collapse_equivalents)

CONFIG = {
    "max_rows": 50000,           # sample larger tables down to this
    "max_key_size": 4,
    "fd_threshold": 0.0,         # raise (e.g. 0.02) for dirty data
    "min_rhs_distinct": 5,
    "max_lhs_uniqueness": 0.5,
    "min_rows_for_confidence": 100,
    "min_rows_per_lhs_value": 2,
}

def id_like(name):
    n = name.lower()
    return n.endswith("id") or n.endswith("key") or n.endswith("code")

def choose_primary_key(keys):
    if not keys:
        return None, 0
    smallest = min(len(k) for k in keys)
    same_size = [k for k in keys if len(k) == smallest]
    best = max(same_size, key=lambda k: sum(id_like(c) for c in k))
    return best, len(same_size)

def analyze(df, config=None):
    from statistical import discover
    from robustness import search_keys, quality_notes
    cfg = {**CONFIG, "max_lhs":2,"max_tests":1000,"min_repeated":10,"min_coverage":0.9,"alpha":0.05,"permutations":1999, **(config or {})}
    notes=[]; evidence=[]
    raw_n=len(df); df=df.drop_duplicates().reset_index(drop=True)
    n=len(df)
    notes.append(f"Full-data key validation on {n} distinct rows; {raw_n-n} exact duplicate rows excluded from inference only.")
    keys, key_tests, key_truncated = search_keys(df, cfg["max_key_size"], cfg.get("max_key_tests", 5000))
    notes.append(f"Key search: {key_tests} combinations considered, maximum width {cfg['max_key_size']}; full-data uniqueness checked for surviving candidates.")
    if key_truncated: notes.append("Key search budget reached; candidate list is incomplete.")
    pk,ties=choose_primary_key(keys)
    for k in keys:
        evidence.append(dict(claim=f"{list(k)} is an observed candidate key",numbers=f"{n} distinct rows, zero nulls or key collisions",rating="observed; business intent unverified"))
    if pk:
        evidence.append(dict(claim=f"{list(pk)} is the proposed primary key",numbers=f"{ties} equally small candidates; original naming tie-break retained",rating="provisional"))
    else: notes.append("No observed key within configured search limits.")
    stats,truncated=discover(df,cfg)
    fds=[]; ratings={}
    for r in stats:
        if r['error'] is None or r['error']>cfg['fd_threshold']: continue
        lhs,rhs=r['lhs'],r['rhs']
        evidence.append(dict(claim=f"{', '.join(lhs)} -> {rhs}",numbers=f"error={r['error']:.4f}; coverage={r['coverage']:.1%}; repeated rows={r['repeated']}; repeated groups={r['groups']}; {r['method']} p={r['p']:.4g}; BH q={r['q']:.4g}",rating=r['status']))
        # Existing renderer only supports singleton determinants; never silently truncate composites.
        if len(lhs)==1 and r['status']=='supported':
            fds.append((lhs,rhs,0.)); ratings[(lhs,rhs)]='supported'
    # Reciprocal exact supported singleton FDs describe equivalent observed
    # identifiers. Choose one representative for the legacy layout only.
    # Keep every original hypothesis in the evidence report.
    _, representatives = collapse_equivalents(fds)
    supported_pairs = {(lhs[0], rhs) for lhs, rhs, _ in fds}
    fds = [(lhs, rhs, err) for lhs, rhs, err in fds
           if representatives.get(lhs[0], lhs[0]) == lhs[0]
           or (rhs != representatives.get(lhs[0], lhs[0])
               and (representatives.get(lhs[0], lhs[0]), rhs) not in supported_pairs)]
    ratings = {(lhs, rhs): ratings[(lhs, rhs)] for lhs, rhs, _ in fds}
    notes.append("Reciprocal supported singleton dependencies are consolidated for layout; all statistical evidence is retained.")
    notes.append(f"Statistical search: {len(stats)} hypotheses; exact-mode conditional permutation bounds (approximate mode: {cfg['permutations']} permutations); BH alpha={cfg['alpha']}. Composite findings are evidence-only until decomposition supports them.")
    if truncated: notes.append("FD search budget reached; discovery is incomplete.")
    if n>cfg['max_rows']: notes.append("FD screening sampled; supported dependencies checked on full distinct data.")
    notes.append("Statistical support is not semantic proof; confidence scores remain heuristic. BH control assumes independence or suitable positive dependence; overlapping FD tests may not satisfy this assumption.")
    return dict(profile=profile(df),keys=keys,primary_key=pk,fds=fds,fd_ratings=ratings,evidence=evidence,notes=notes,statistical_results=stats)

def print_report(res):
    print("PROFILE")
    print(res["profile"].to_string(index=False))
    if res["notes"]:
        print("\nNOTES")
        for note in res["notes"]:
            print(" -", note)
    print("\nEVIDENCE")
    for e in res["evidence"]:
        print(f"[{e['rating']}] {e['claim']}  ({e['numbers']})")

if __name__ == "__main__":
    path = sys.argv[1]
    df = pd.read_csv(path) if path.lower().endswith(".csv") else pd.read_excel(path)
    print_report(analyze(df))