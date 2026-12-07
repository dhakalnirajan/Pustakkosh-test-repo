import numpy as np
def precision_at_k(recommended, relevant, k=10):
    top=list(recommended[:k])
    return len(set(top)&set(relevant))/max(1,k)
def recall_at_k(recommended,relevant,k=10):
    relevant=set(relevant)
    return len(set(recommended[:k])&relevant)/max(1,len(relevant))
def ndcg_at_k(recommended,relevant,k=10):
    rel=set(relevant); gains=np.array([1.0 if x in rel else 0.0 for x in recommended[:k]])
    dcg=sum(g/np.log2(i+2) for i,g in enumerate(gains))
    ideal=sum(1/np.log2(i+2) for i in range(min(k,len(rel))))
    return float(dcg/ideal) if ideal else 0.0
