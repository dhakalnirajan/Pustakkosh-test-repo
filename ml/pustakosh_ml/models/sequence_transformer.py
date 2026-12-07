"""Shared Transformer encoder for byte-level and word-level next-item prediction."""
import argparse, json, re, unicodedata
from pathlib import Path
import pandas as pd
import torch
from torch import nn
from torch.utils.data import Dataset,DataLoader

class MetadataTokenizer:
    def __init__(self,level="word",max_vocab=30000): self.level=level;self.max_vocab=max_vocab;self.stoi={"<pad>":0,"<unk>":1}
    def split(self,text):
        text=unicodedata.normalize("NFKC",str(text)).lower()
        if self.level=="byte": return [f"b{x:02x}" for x in text.encode("utf-8")]
        return re.findall(r"[\w]+|[^\w\s]",text,flags=re.UNICODE)
    def fit(self,texts):
        from collections import Counter
        c=Counter(t for x in texts for t in self.split(x))
        for token,_ in c.most_common(self.max_vocab-2): self.stoi.setdefault(token,len(self.stoi))
        return self
    def encode(self,text,max_len): return [self.stoi.get(t,1) for t in self.split(text)[:max_len]]
    def save(self,path): Path(path).write_text(json.dumps({"level":self.level,"stoi":self.stoi},ensure_ascii=False))

class MetadataSequenceDataset(Dataset):
    def __init__(self,frame,tokenizer,max_len=96):
        self.rows=[]
        for r in frame.itertuples():
            ids=tokenizer.encode(r.text,max_len)
            if len(ids)>=2: self.rows.append(ids)
    def __len__(self): return len(self.rows)
    def __getitem__(self,i):
        x=self.rows[i]; return torch.tensor(x[:-1],dtype=torch.long),torch.tensor(x[1:],dtype=torch.long)

def collate(batch):
    n=max(len(x[0]) for x in batch); xs=torch.zeros(len(batch),n,dtype=torch.long);ys=torch.full((len(batch),n),-100,dtype=torch.long)
    for i,(x,y) in enumerate(batch): xs[i,:len(x)]=x;ys[i,:len(y)]=y
    return xs,ys

class MetadataTransformer(nn.Module):
    def __init__(self,vocab_size,d_model=128,nhead=4,layers=3,dropout=.1,max_len=96):
        super().__init__();self.token=nn.Embedding(vocab_size,d_model,padding_idx=0);self.pos=nn.Embedding(max_len,d_model)
        layer=nn.TransformerEncoderLayer(d_model,nhead,4*d_model,dropout,batch_first=True,norm_first=True,activation="gelu")
        self.encoder=nn.TransformerEncoder(layer,layers);self.norm=nn.LayerNorm(d_model);self.head=nn.Linear(d_model,vocab_size);self.max_len=max_len
    def forward(self,x):
        b,n=x.shape;pos=torch.arange(n,device=x.device).unsqueeze(0);mask=torch.triu(torch.ones(n,n,device=x.device,dtype=torch.bool),diagonal=1)
        h=self.token(x)+self.pos(pos);h=self.encoder(h,mask=mask,src_key_padding_mask=x.eq(0));return self.head(self.norm(h))

def train(args):
    torch.manual_seed(args.seed)
    if torch.cuda.is_available():torch.cuda.manual_seed_all(args.seed)
    df=pd.read_csv(args.input).fillna("");text=(df.title.astype(str)+" "+df.get("description",pd.Series("",index=df.index)).astype(str)+" "+df.get("subjects",pd.Series("",index=df.index)).astype(str)).tolist()
    tok=MetadataTokenizer(args.level,args.vocab).fit(text);frame=pd.DataFrame({"text":text});ds=MetadataSequenceDataset(frame,tok,args.max_len)
    if not len(ds): raise ValueError("No metadata sequences long enough to train")
    loader=DataLoader(ds,batch_size=args.batch_size,shuffle=True,collate_fn=collate)
    device="cuda" if torch.cuda.is_available() and not args.cpu else "cpu";model=MetadataTransformer(len(tok.stoi),args.d_model,args.heads,args.layers,args.dropout,args.max_len).to(device)
    opt=torch.optim.AdamW(model.parameters(),lr=args.lr,weight_decay=.01);scaler=torch.amp.GradScaler("cuda",enabled=device=="cuda")
    for epoch in range(args.epochs):
        model.train();total=0
        for x,y in loader:
            x,y=x.to(device),y.to(device);opt.zero_grad(set_to_none=True)
            with torch.autocast(device_type="cuda",enabled=device=="cuda"): logits=model(x);loss=nn.functional.cross_entropy(logits.reshape(-1,logits.size(-1)),y.reshape(-1),ignore_index=-100)
            scaler.scale(loss).backward();scaler.unscale_(opt);nn.utils.clip_grad_norm_(model.parameters(),1.0);scaler.step(opt);scaler.update();total+=loss.item()
        print(f"epoch={epoch+1} loss={total/max(1,len(loader)):.4f}")
    out=Path(args.output);out.mkdir(parents=True,exist_ok=True);torch.save({"state_dict":model.cpu().state_dict(),"config":{"vocab_size":len(tok.stoi),"d_model":args.d_model,"heads":args.heads,"layers":args.layers,"dropout":args.dropout,"max_len":args.max_len,"level":args.level}},out/f"{args.level}_transformer.pt");tok.save(out/f"{args.level}_tokenizer.json")

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--input",required=True);p.add_argument("--output",default="models/transformers");p.add_argument("--level",choices=["byte","word"],default="word");p.add_argument("--vocab",type=int,default=30000);p.add_argument("--max-len",type=int,default=96);p.add_argument("--d-model",type=int,default=128);p.add_argument("--heads",type=int,default=4);p.add_argument("--layers",type=int,default=3);p.add_argument("--dropout",type=float,default=.1);p.add_argument("--batch-size",type=int,default=64);p.add_argument("--epochs",type=int,default=5);p.add_argument("--lr",type=float,default=3e-4);p.add_argument("--seed",type=int,default=42);p.add_argument("--cpu",action="store_true");train(p.parse_args())
