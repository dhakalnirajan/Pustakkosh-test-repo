import argparse, json
from pathlib import Path
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from .normalize import normalize_text

def train(input_csv, output_dir):
    df=pd.read_csv(input_csv).fillna("")
    required={"work_id","title"}
    if not required.issubset(df.columns): raise ValueError(f"CSV must contain {required}")
    text=(df["title"].astype(str)+" "+df.get("description",pd.Series([""]*len(df))).astype(str)+" "+df.get("subjects",pd.Series([""]*len(df))).astype(str)).map(normalize_text)
    vectorizer=TfidfVectorizer(ngram_range=(1,2),min_df=1,max_features=200000,sublinear_tf=True)
    matrix=vectorizer.fit_transform(text)
    out=Path(output_dir);out.mkdir(parents=True,exist_ok=True)
    import joblib
    joblib.dump(vectorizer,out/"tfidf_vectorizer.joblib")
    from scipy.sparse import save_npz
    save_npz(out/"work_tfidf.npz",matrix)
    (out/"metadata.json").write_text(json.dumps({"model":"tfidf-content-v1","rows":len(df),"work_ids":df["work_id"].astype(int).tolist(),"features":matrix.shape[1]},indent=2))
    return matrix
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--input",required=True);p.add_argument("--output",default="models/content");a=p.parse_args();train(a.input,a.output)
