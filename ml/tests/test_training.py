import pandas as pd
from pustakosh_ml.models.recent_q_attention import RecentQDataset,RecentQAttention
from pustakosh_ml.models.sequence_transformer import MetadataTokenizer
from pustakosh_ml.models.ngram import train

def test_recent_q_dataset_holds_out_last_per_tenant_user():
    frame=pd.DataFrame({"tenant_id":[1,1,1,2,2,2],"user_id":[1,1,1,1,1,1],"work_id":[10,11,12,20,21,22],"timestamp":pd.date_range("2026-01-01",periods=6,tz="UTC")})
    train_ds=RecentQDataset(frame,q=2,validation=False)
    valid_ds=RecentQDataset(frame,q=2,validation=True)
    assert len(train_ds)==2 and len(valid_ds)==2
    assert valid_ds[0][1] in {12,22}

def test_byte_and_word_tokenizers_are_distinct():
    text="नेपाली पुस्तक"
    byte=MetadataTokenizer("byte").fit([text]);word=MetadataTokenizer("word").fit([text])
    assert byte.encode(text,100)!=word.encode(text,100)

def test_word_ngram_artifact(tmp_path):
    frame=pd.DataFrame({"work_id":[1,2,3],"title":["red planet","blue planet","red star"],"subjects":["space","space","astronomy"]})
    source=tmp_path/"catalog.csv";frame.to_csv(source,index=False)
    matrix=train(source,tmp_path/"model",kind="word",nmin=1,nmax=2)
    assert matrix.shape[0]==3
    assert (tmp_path/"model"/"word_ngram_manifest.json").exists()

def test_dataset_builder_writes_tenant_aware_temporal_split(tmp_path):
    from pustakosh_ml.dataset import build
    catalog=pd.DataFrame({"work_id":[1,2,3,4],"title":["a","b","c","d"]})
    events=pd.DataFrame({"tenant_id":[1,1,1,2,2,2],"user_id":[7,7,7,7,7,7],"work_id":[1,2,3,2,3,4],"event_type":["view","save","finish_reading"]*2,"timestamp":pd.date_range("2026-01-01",periods=6,tz="UTC")})
    cp=tmp_path/"catalog.csv";ep=tmp_path/"events.csv";catalog.to_csv(cp,index=False);events.to_csv(ep,index=False)
    out=build(ep,cp,tmp_path/"out",min_events=2)
    manifest=__import__("json").loads((out/"dataset_manifest.json").read_text())
    assert manifest["users"]==2 and manifest["tenants"]==2
    assert (out/"train.csv").exists() and (out/"validation.csv").exists()


def test_recent_q_attention_masks_padding_class():
    import torch
    model=RecentQAttention(n_items=5,dim=16,heads=4,layers=1,q=4)
    logits=model(torch.tensor([[0,1,2],[0,0,3]]))
    assert torch.all(logits[:,0] < -1e20)
