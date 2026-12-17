"""Local hybrid retrieval: bounded rank fusion, explicit channel provenance.
Similarity thresholds are provisional retrieval settings, not confidence estimates.
"""
import numpy as np
import hashlib

class HybridRetriever:
    def __init__(self, lexical, encoder, model_id, min_similarity=.35, candidate_limit=50, rrf_k=60):
        if not -1 <= min_similarity <= 1 or candidate_limit < 1 or rrf_k < 1:
            raise ValueError('Invalid retrieval settings')
        self.lexical=lexical; self.encoder=encoder; self.model_id=model_id
        self.min_similarity=min_similarity; self.candidate_limit=candidate_limit; self.rrf_k=rrf_k
        self.docs=lexical.docs
        self.matrix=self._encode([d['text'] for d in self.docs]) if self.docs else None
    def _encode(self,texts):
        a=np.asarray(self.encoder.encode(texts),dtype=float)
        if a.ndim!=2 or a.shape[0]!=len(texts) or not a.shape[1] or not np.isfinite(a).all():
            raise ValueError('Invalid embeddings')
        norms=np.linalg.norm(a,axis=1,keepdims=True)
        if not np.isfinite(norms).all() or (norms<=1e-12).any():
            raise ValueError('Invalid embedding norms')
        return a/norms
    def search(self,query,k=3,allowed_ids=None):
        if not self.docs or not query.strip() or k<=0: return []
        from semantic import expand, GENERIC, tokens
        # Generic identifiers alone are not evidence of a domain relationship.
        if not set(expand(query))-GENERIC: return []
        limit=min(len(self.docs),max(k,self.candidate_limit))
        lexical=[h for h in self.lexical.search(query,k=len(self.docs)) if allowed_ids is None or h["id"] in allowed_ids][:limit]
        q=self._encode([query])[0]
        if q.shape[0]!=self.matrix.shape[1]: raise ValueError('Embedding dimension mismatch')
        scores=np.clip(self.matrix@q,-1,1)
        dense=sorted([(d,float(s)) for d,s in zip(self.docs,scores) if s>=self.min_similarity and (allowed_ids is None or d["id"] in allowed_ids)],key=lambda x:(-x[1],x[0]['id']))[:limit]
        hits={}
        for rank,h in enumerate(lexical,1):
            hits[h['id']]={**h,'bm25_score':h['retrieval_score'],'lexical_rank':rank,'retrieval_score':1/(self.rrf_k+rank)}
        for rank,(d,s) in enumerate(dense,1):
            h=hits.setdefault(d['id'],dict(id=d['id'],source=d['source'],excerpt=d['text'],sha256=hashlib.sha256(d['text'].encode()).hexdigest(),matched_terms=sorted(set(tokens(query)) & set(tokens(d['text']))),retrieval_score=0.,provenance={k:d[k] for k in ('publisher','section','domain','text_kind','scope','reviewed_on','design_advice') if k in d}))
            h.update(dense_rank=rank,cosine_similarity=s); h['retrieval_score']+=1/(self.rrf_k+rank)
        for h in hits.values():
            h['retrieval_channels']=[name for name,key in [('bm25','lexical_rank'),('dense','dense_rank')] if key in h]
        return sorted(hits.values(),key=lambda h:(-h['retrieval_score'],h['id']))[:k]

def local_encoder(model):
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer(model,local_files_only=True)
