"""Build reproducible interaction and catalog datasets; raw reader files are never accepted."""
from pathlib import Path
import argparse, json
import pandas as pd

def build(interactions_path,catalog_path,out_dir,min_events=2):
    interactions=pd.read_csv(interactions_path)
    catalog=pd.read_csv(catalog_path).fillna("")
    required={"user_id","work_id","event_type","timestamp"}
    missing=required-set(interactions.columns)
    if missing: raise ValueError(f"Interaction data missing columns: {sorted(missing)}")
    interactions["timestamp"]=pd.to_datetime(interactions.timestamp,utc=True,errors="coerce")
    interactions=interactions.dropna(subset=["timestamp"])
    interactions=interactions[interactions.work_id.isin(catalog.work_id)]
    weights={"finish_reading":5.0,"rate":4.0,"save":3.5,"start_reading":2.5,"click":1.0,"view":0.5,"dismiss":-1.0}
    interactions["strength"]=interactions.event_type.map(weights).fillna(0.0)
    if "rating_value" in interactions.columns:
        rate_rows=interactions.event_type.eq("rate")
        interactions.loc[rate_rows,"strength"]=0.0
        rated=rate_rows & interactions.rating_value.notna()
        interactions.loc[rated,"strength"]=interactions.loc[rated,"rating_value"].astype(float)-3.0
    sort_cols=(["tenant_id"] if "tenant_id" in interactions.columns else [])+["user_id","timestamp","work_id","event_type"]
    interactions=interactions.sort_values(sort_cols,kind="mergesort")
    group_keys=["user_id"] if "tenant_id" not in interactions.columns else ["tenant_id","user_id"]
    counts=interactions.groupby(group_keys).size()
    valid_groups=counts[counts>=min_events].index
    if len(group_keys)==1: interactions=interactions[interactions.user_id.isin(valid_groups)]
    else: interactions=interactions[pd.MultiIndex.from_frame(interactions[group_keys]).isin(valid_groups)]
    out=Path(out_dir);out.mkdir(parents=True,exist_ok=True)
    interactions.to_csv(out/"interactions.csv",index=False)
    catalog.to_csv(out/"catalog.csv",index=False)
    # Temporal split: each user's final observed interaction is validation; prior rows train.
    interactions["sequence_position"]=interactions.groupby(group_keys).cumcount()
    interactions["sequence_length"]=interactions.groupby(group_keys).work_id.transform("size")
    train=interactions[interactions.sequence_position < interactions.sequence_length-1]
    valid=interactions[interactions.sequence_position == interactions.sequence_length-1]
    train.to_csv(out/"train.csv",index=False);valid.to_csv(out/"validation.csv",index=False)
    (out/"dataset_manifest.json").write_text(json.dumps({"interaction_rows":len(interactions),"catalog_rows":len(catalog),"users":int(interactions[group_keys].drop_duplicates().shape[0]),"tenants":int(interactions.tenant_id.nunique()) if "tenant_id" in interactions.columns else 1,"works":int(interactions.work_id.nunique()),"split":"per-user leave-last-one-out temporal","book_files_collected":False},indent=2))
    return out
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--interactions",required=True);p.add_argument("--catalog",required=True);p.add_argument("--output",default="data/processed/v1");p.add_argument("--min-events",type=int,default=2);a=p.parse_args();build(a.interactions,a.catalog,a.output,a.min_events)
