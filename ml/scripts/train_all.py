"""Train catalog baselines and neural experiments; optionally add tenant-export RBM."""
import argparse, subprocess, sys
from pathlib import Path

p=argparse.ArgumentParser()
p.add_argument("--catalog",required=True)
p.add_argument("--interactions",required=True)
p.add_argument("--output",default="models")
p.add_argument("--epochs",type=int,default=5)
p.add_argument("--export",default=None,help="Optional versioned schema-v3 tenant export for RBM CD-k training")
p.add_argument("--rbm-hidden-units",type=int,default=128)
p.add_argument("--rbm-epochs",type=int,default=12)
a=p.parse_args()

def run(args):
    subprocess.run([sys.executable,*map(str,args)],check=True)

run(["-m","pustakosh_ml.train_content","--input",a.catalog,"--output",f"{a.output}/content"])
run(["-m","pustakosh_ml.models.ngram","--input",a.catalog,"--output",f"{a.output}/ngram-word","--kind","word","--min-n","1","--max-n","3"])
run(["-m","pustakosh_ml.models.ngram","--input",a.catalog,"--output",f"{a.output}/ngram-char","--kind","char","--min-n","2","--max-n","5"])
run(["-m","pustakosh_ml.models.sequence_transformer","--input",a.catalog,"--output",f"{a.output}/transformer-byte","--level","byte","--epochs",str(a.epochs)])
run(["-m","pustakosh_ml.models.sequence_transformer","--input",a.catalog,"--output",f"{a.output}/transformer-word","--level","word","--epochs",str(a.epochs)])
run(["-m","pustakosh_ml.models.recent_q_attention","--input",a.interactions,"--output",f"{a.output}/recent-q-attention","--epochs",str(a.epochs)])
if a.export:
    rbm_script=Path(__file__).resolve().with_name("train_rbm.py")
    run([rbm_script,"--export",a.export,"--output",f"{a.output}/rbm","--hidden-units",str(a.rbm_hidden_units),"--epochs",str(a.rbm_epochs)])
