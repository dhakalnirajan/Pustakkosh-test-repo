"""Character/word n-gram metadata recommenders. Train on catalog metadata only."""
from pathlib import Path
import argparse, json, joblib, pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.preprocessing import normalize
from scipy.sparse import save_npz

def train(csv_path,out_dir,kind="word",nmin=1,nmax=3,max_features=300000):
    df=pd.read_csv(csv_path).fillna("")
    if not {"work_id","title"}.issubset(df): raise ValueError("Catalog requires work_id,title")
    text=(df.title.astype(str)+" "+df.get("authors",pd.Series("",index=df.index)).astype(str)+" "+df.get("subjects",pd.Series("",index=df.index)).astype(str)+" "+df.get("description",pd.Series("",index=df.index)).astype(str))
    analyzer="char" if kind=="char" else "word"
    vectorizer=TfidfVectorizer(analyzer=analyzer,ngram_range=(nmin,nmax),min_df=1,max_features=max_features,sublinear_tf=True,strip_accents="unicode")
    matrix=normalize(vectorizer.fit_transform(text))
    out=Path(out_dir);out.mkdir(parents=True,exist_ok=True);joblib.dump(vectorizer,out/f"{kind}_ngram_vectorizer.joblib");save_npz(out/f"{kind}_ngram_matrix.npz",matrix)
    (out/f"{kind}_ngram_manifest.json").write_text(json.dumps({"kind":kind,"ngram_range":[nmin,nmax],"rows":len(df),"work_ids":df.work_id.astype(str).tolist()},indent=2))
    return matrix
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--input",required=True);p.add_argument("--output",default="models/ngram");p.add_argument("--kind",choices=["char","word"],default="word");p.add_argument("--min-n",type=int,default=1);p.add_argument("--max-n",type=int,default=3);p.add_argument("--max-features",type=int,default=300000);a=p.parse_args();train(a.input,a.output,a.kind,a.min_n,a.max_n,a.max_features)
