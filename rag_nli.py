"""Optional offline NLI diagnostic; never promotes general references to business rules."""
from functools import lru_cache

@lru_cache(maxsize=1)
def local_nli(model):
    from transformers import AutoTokenizer, AutoModelForSequenceClassification
    import torch
    tokenizer=AutoTokenizer.from_pretrained(model,local_files_only=True)
    classifier=AutoModelForSequenceClassification.from_pretrained(model,local_files_only=True).eval()
    labels={int(k):str(v).lower() for k,v in classifier.config.id2label.items()}
    if set(labels.values())!={'entailment','neutral','contradiction'}: raise ValueError('NLI model must expose named entailment, neutral and contradiction labels')
    def classify(premise,hypothesis):
        inputs=tokenizer(premise,hypothesis,return_tensors='pt',truncation=True,max_length=512)
        with torch.inference_mode(): scores=classifier(**inputs).logits.softmax(dim=-1)[0].tolist()
        return {labels[i]:float(v) for i,v in enumerate(scores)}
    return classify

def hypothesis(c):
    left=', '.join(c['lhs']); k=c['kind']
    if k=='FD': return f'Equal values of {left} always imply equal values of {c["rhs"]}.'
    if k=='PK': return f'{left} is the designated primary key of this relation.'
    if k=='CK': return f'{left} is a minimal unique identifier of this relation.'
    return f'Values of {left} in {c["child_table"]} reference {", ".join(c["parent_columns"])} in {c["parent_table"]}.'

def diagnose(classifier,claim,hits,allowed_ids):
    import math
    result=[]
    for hit in hits:
        if hit['id'] not in allowed_ids: continue
        scores=classifier(hit['excerpt'],hypothesis(claim))
        if set(scores)!={'entailment','neutral','contradiction'} or any(not isinstance(v,(float,int)) or not math.isfinite(v) or not 0<=v<=1 for v in scores.values()) or abs(sum(scores.values())-1)>1e-4: raise ValueError('Invalid NLI scores')
        result.append(dict(passage_id=hit['id'],label=max(scores,key=scores.get),scores=scores,scope='unmapped_general_reference',used_in_fusion=False))
    return result
