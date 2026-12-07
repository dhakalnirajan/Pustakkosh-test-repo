"""Insert deterministic multilingual demo metadata across two isolated tenants."""
import os,sys
sys.path.insert(0,os.path.join(os.path.dirname(__file__),"..","backend"))
from sqlalchemy import select
from app.db import SessionLocal
from app.models import Tenant,Work,Edition,Author,WorkAuthor
from app.normalization import normalize_text
BOOKS={"public":[
("Muna Madan","Laxmi Prasad Devkota","ne","Nepali poetry|classic|love",1959),
("Shirishko Phool","Parijat","ne","Nepali novel|literature|existentialism",1965),
("Palpasa Café","Narayan Wagle","ne","Nepali novel|war|contemporary",2005),
("Seto Dharti","Amar Neupane","ne","Nepali novel|history|literature",2012),
("Karnali Blues","Buddhisagar","ne","Nepali novel|family|coming of age",2010),
("Godaan","Munshi Premchand","hi","Hindi novel|rural life|classic",1936),
("Gunahon Ka Devta","Dharamvir Bharati","hi","Hindi novel|romance|classic",1949),
("Raag Darbari","Shrilal Shukla","hi","Hindi satire|politics|classic",1968),
("The Selfish Gene","Richard Dawkins","en","evolution|biology|science",1976),
("Cosmos","Carl Sagan","en","astronomy|science|cosmology",1980),
("The Dispossessed","Ursula K. Le Guin","en","science fiction|political philosophy",1974),
("Meditations","Marcus Aurelius","en","stoicism|philosophy|classics",180)],
"demo-lab":[("Patanjali Yoga Sutras","Patanjali","sa","philosophy|yoga|classical",400),("Gitanjali","Rabindranath Tagore","bn","poetry|literature",1910)]}
def main():
 with SessionLocal() as db:
  for slug,books in BOOKS.items():
   tenant=db.scalar(select(Tenant).where(Tenant.slug==slug))
   if not tenant:tenant=Tenant(slug=slug,name="Pustakosh "+slug.title());db.add(tenant);db.flush()
   for title,author_name,lang,subjects,year in books:
    norm=normalize_text(title)
    w=db.scalar(select(Work).where(Work.tenant_id==tenant.id,Work.normalized_title==norm))
    if w:continue
    w=Work(tenant_id=tenant.id,title=title,normalized_title=norm,language=lang,subjects=subjects,description=f"Bibliographic seed record for {title}. Replace or enrich using verified catalog metadata.")
    db.add(w);db.flush();a=db.scalar(select(Author).where(Author.name==author_name))
    if not a:a=Author(name=author_name);db.add(a);db.flush()
    db.add(WorkAuthor(work_id=w.id,author_id=a.id));db.add(Edition(work_id=w.id,publish_year=year))
  db.commit()
 print("Seeded multilingual metadata for public and demo-lab tenants; no book contents were stored.")
if __name__=="__main__":main()
