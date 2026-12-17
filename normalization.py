"""Conditional relational proofs, independent of the legacy layout and ranking."""
from itertools import combinations

def closure(attrs, fds):
    out=set(attrs)
    while True:
        old=len(out)
        for lhs,rhs in fds:
            if lhs <= out: out.add(rhs)
        if len(out)==old: return frozenset(out)

def minimal_cover(fds):
    f=list(dict.fromkeys((frozenset(x),y) for x,y in fds if y not in x))
    for i,(x,y) in enumerate(f):
        for a in sorted(x):
            if y in closure(x-{a},f): x=x-{a}; f[i]=(x,y)
    f=list(dict.fromkeys(f))
    i=0
    while i<len(f):
        x,y=f[i]
        if y in closure(x,f[:i]+f[i+1:]): f.pop(i)
        else: i+=1
    return f

def key_for(attrs,fds):
    k=set(attrs)
    for a in sorted(attrs):
        if set(attrs)<=closure(k-{a},fds): k.remove(a)
    return frozenset(k)

def synthesize(attrs,fds):
    f=minimal_cover(fds); groups={}
    for x,y in f: groups.setdefault(x,set(x)).add(y)
    rels=list(dict.fromkeys(frozenset(r) for r in groups.values()))
    rels=[r for r in rels if not any(r<s for s in rels)]
    k=key_for(attrs,f)
    if not any(k<=r for r in rels): rels.append(k)
    return rels

def chase(attrs,rels,fds):
    if not rels: return False
    cols=list(attrs); rows=[[('a',c) if c in r else ('b',i,c) for c in cols] for i,r in enumerate(rels)]
    while True:
        changed=False
        for x,y in fds:
            ix=[cols.index(c) for c in x]; j=cols.index(y)
            for i,k in combinations(range(len(rows)),2):
                if all(rows[i][z]==rows[k][z] for z in ix) and rows[i][j]!=rows[k][j]:
                    a,b=rows[i][j],rows[k][j]
                    if b[0]=='a': a,b=b,a
                    for row in rows:
                        for z,v in enumerate(row):
                            if v==b: row[z]=a
                    changed=True
        if any(all(v==('a',c) for v,c in zip(row,cols)) for row in rows): return True
        if not changed: return False

def projected(r,fds):
    out=[]
    for n in range(len(r)+1):
        for x in combinations(sorted(r),n):
            x=frozenset(x)
            out.extend((x,y) for y in sorted((closure(x,fds)&r)-x))
    return out

def verify(attrs,rels,fds,budget=4096):
    attrs=frozenset(attrs); rels=[frozenset(r) for r in rels]
    covered=bool(rels) and frozenset().union(*rels)==attrs
    if not covered: return {'coverage':False,'lossless':None,'preserved':None,'forms':[], 'missing':sorted(attrs-frozenset().union(*rels))}
    # Bound expensive operations; unknown is not failure or success.
    lossless=chase(sorted(attrs),rels,fds) if len(rels)<=40 and len(attrs)<=80 and len(fds)<=200 else None
    if sum(2**len(r) for r in rels)>budget:
        return dict(coverage=True,lossless=lossless,preserved=None,forms=[],missing=[])
    projections=[projected(r,fds) for r in rels]; union=[fd for p in projections for fd in p]
    lost=[(sorted(x),y) for x,y in fds if y not in closure(x,union)]
    forms=[]
    for r,p in zip(rels,projections):
        keys=[]
        for n in range(len(r)+1):
            for x in combinations(sorted(r),n):
                x=frozenset(x)
                if not any(k<=x for k in keys) and r<=closure(x,fds): keys.append(x)
        prime=frozenset().union(*keys); violations=[(sorted(x),y) for x,y in p if not r<=closure(x,fds)]
        third=[(x,y) for x,y in violations if y not in prime]
        second=[(x,y) for x,y in violations if y not in prime and any(set(x)<k for k in keys)]
        forms.append(dict(attributes=sorted(r),keys=[sorted(k) for k in keys],bcnf=not violations,third=not third,second=not second,violations=violations[:8],third_violations=third[:8],second_violations=second[:8]))
    return dict(coverage=True,lossless=lossless,preserved=not lost,lost=lost,forms=forms,missing=[])

def report(attrs,res,design):
    f=[(frozenset(r['lhs']),r['rhs']) for r in res['statistical_results'] if r['status']=='supported' and r.get('full_exact') and r.get('full_coverage')==1]
    # Observed uniqueness is not promoted into the formal assumption set.
    cover=minimal_cover(f); alt=synthesize(attrs,cover)
    legacy=[t['cols'] for t in design['tables'] if t['kind']!='list']
    return dict(fds=f,cover=cover,alternative=alt,legacy_check=verify(attrs,legacy,f),alternative_check=verify(attrs,alt,f))

def bcnf_decompose(attrs,fds,budget=4096):
    """Split on projected non-superkey determinants; report incomplete on budget."""
    pending=[frozenset(attrs)]; done=[]; steps=[]; remaining=budget
    while pending:
        r=pending.pop(); cost=2**len(r)
        if cost>remaining: return dict(relations=done+[r]+pending,steps=steps,complete=False)
        remaining-=cost
        violation=None
        for x,y in projected(r,fds):
            determined=closure(x,fds)&r
            if determined!=r:
                violation=(x,determined); break
        if violation is None: done.append(r); continue
        x,d=violation; other=r-(d-x)
        steps.append((sorted(r),sorted(x),sorted(d-x),sorted(d),sorted(other)))
        pending.extend([other,d])
    return dict(relations=list(dict.fromkeys(done)),steps=steps,complete=True)
