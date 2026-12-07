from app.recommend import weighted_rrf

def test_weighted_rrf_fuses_rankings():
    result=weighted_rrf([[1,2],[2,3]],[1,1])
    assert result[0][0]==2
    assert len(result)==3

def test_weighted_rrf_respects_weights():
    result=weighted_rrf([[1],[2]],[0.1,2])
    assert result[0][0]==2

def test_trained_content_artifact_is_used_when_row_manifest_matches(tmp_path,monkeypatch):
    import json,joblib
    import pandas as pd
    from scipy.sparse import save_npz
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from app.config import settings
    from app.db import Base
    from app.models import Tenant,User,Work,Rating
    from app.recommend import recommend_for_user

    model_dir=tmp_path/"models";content=model_dir/"content";content.mkdir(parents=True)
    catalog=pd.DataFrame({"work_id":[1,2,3],"title":["astronomy stars","astronomy galaxies","romance novel"],"subjects":["space astronomy","space galaxies","romance"]})
    vectorizer=TfidfVectorizer(ngram_range=(1,2));matrix=vectorizer.fit_transform(catalog.title+" "+catalog.subjects)
    joblib.dump(vectorizer,content/"tfidf_vectorizer.joblib");save_npz(content/"work_tfidf.npz",matrix)
    (content/"metadata.json").write_text(json.dumps({"work_ids":[1,2,3]}))
    monkeypatch.setattr(settings,"model_dir",str(model_dir))
    engine=create_engine(f"sqlite:///{tmp_path/'rec.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        tenant=Tenant(slug="public",name="Public");db.add(tenant);db.flush()
        user=User(tenant_id=tenant.id,email="x@example.com",password_hash="x",display_name="X");db.add(user);db.flush()
        works=[Work(id=i,tenant_id=tenant.id,title=t,normalized_title=t,subjects=s) for i,t,s in [(1,"Astronomy stars","space astronomy"),(2,"Astronomy galaxies","space galaxies"),(3,"Romance novel","romance")]]
        db.add_all(works);db.flush();db.add(Rating(tenant_id=tenant.id,user_id=user.id,work_id=1,value=5));db.commit()
        results=recommend_for_user(db,user.id,limit=2,tenant_id=tenant.id)
        assert results and results[0]["id"]==2
    Base.metadata.drop_all(engine);engine.dispose()
