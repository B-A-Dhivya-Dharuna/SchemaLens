"""Bounded statistical discovery. Observed constraints are not business rules."""
from itertools import combinations
from math import lgamma, log, exp


def exact_agreement_bound(groups, margins):
    """Conservative conditional permutation tail bound for zero violations.

    Under iid empirical label probabilities, homogeneous groups are independent.
    Conditioning on the observed label counts yields the permutation null.
    P(A|B) <= P(A)/P(B). Compute in log space.
    """
    n = int(sum(margins))
    probs = np.asarray(margins, dtype=float) / n
    lp = np.log(probs)
    log_counts = lgamma(n+1) - sum(lgamma(int(c)+1) for c in margins) + float(np.dot(margins, lp))
    log_event = 0.0
    sizes, multiplicities = np.unique(groups, return_counts=True)
    for size, count in zip(sizes, multiplicities):
        if size <= 1: continue
        z = size * lp
        m = float(z.max())
        log_event += int(count) * (m + log(float(np.exp(z-m).sum())))
    return min(1.0, max(np.finfo(float).tiny, exp(max(-708., min(0., log_event-log_counts+1e-9)))))

import numpy as np
import pandas as pd


def discover(df, cfg):
    rng = np.random.default_rng(0)
    sample = df.sample(min(len(df), cfg['max_rows']), random_state=0)
    results = []
    cols = list(df.columns)
    budget = cfg['max_tests']
    truncated = False
    for size in range(1, cfg['max_lhs']+1):
        for lhs in combinations(cols, size):
            for rhs in cols:
                if rhs in lhs: continue
                if len(results) >= budget:
                    truncated = True; break
                sub = sample[list(lhs)+[rhs]].dropna()
                n = len(sub)
                row = dict(lhs=lhs,rhs=rhs,coverage=n/max(len(sample),1),error=None,p=1.,q=1.,repeated=0,groups=0,status='insufficient evidence',method='not tested')
                results.append(row)
                if not n: continue
                g = sub.groupby(list(lhs),sort=False,observed=True).ngroup().to_numpy(dtype=int)
                y = pd.factorize(sub[rhs])[0]
                counts = np.bincount(g); repeated = counts[g]>1
                row['repeated'] = int(repeated.sum()); row['groups'] = int((counts>1).sum())
                def agreement(v):
                    pairs = g.astype(np.int64)*int(y.max()+1)+v
                    u,c = np.unique(pairs,return_counts=True)
                    best = np.zeros(len(counts),dtype=int)
                    np.maximum.at(best,u//int(y.max()+1),c)
                    return int(best.sum())
                observed = agreement(y); row['error'] = 1-observed/n
                if len(counts)==n or len(np.unique(y))<2 or row['repeated']<cfg['min_repeated'] or row['groups']<2 or row['coverage']<cfg['min_coverage'] or row['error']>cfg['fd_threshold']: continue
                # Exact-FD mode uses a conservative analytic tail bound; approximate mode
                # uses the same fixed permutation test for every eligible hypothesis.
                if cfg['fd_threshold']==0:
                    row['p']=exact_agreement_bound(counts,np.bincount(y)); row['method']='conditional permutation bound'
                else:
                    exceed = sum(agreement(rng.permutation(y))>=observed for _ in range(cfg['permutations']))
                    row['p']=(1+exceed)/(1+cfg['permutations']); row['method']='Monte Carlo permutation'
            if truncated: break
        if truncated: break
    order=sorted(range(len(results)),key=lambda i:results[i]['p']); q=1.
    for rank in range(len(order),0,-1):
        r=results[order[rank-1]]; q=min(q,r['p']*len(order)/rank); r['q']=q
    for r in results:
        if r['q']<=cfg['alpha']:
            sub=df[list(r['lhs'])+[r['rhs']]].dropna()
            exact=bool(len(sub) and sub.groupby(list(r['lhs']),observed=True)[r['rhs']].nunique().max()==1)
            r['full_exact']=exact; r['full_coverage']=len(sub)/max(len(df),1)
            r['status']='supported' if exact and r['full_coverage']==1 else 'review: missing or conflicting full-data values'
    return results,truncated
