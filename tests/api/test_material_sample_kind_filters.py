import io

from PIL import Image

import app as app_module


def _upload(client, project_id: str, filename: str, dataset_id: str = "default"):
    payload = io.BytesIO()
    Image.new("RGB", (96, 80), "#dbeafe").save(payload, format="JPEG")
    response = client.post(
        f"/api/projects/{project_id}/images",
        files=[("files", (filename, payload.getvalue(), "image/jpeg"))],
        data={"dataset_id": dataset_id},
    )
    assert response.status_code == 200, response.text
    return response.json()["uploaded"][0]


def _box():
    return {"id": "sample-box", "label": "fire", "x1": 5, "y1": 6, "x2": 60, "y2": 64}


def test_positive_and_negative_tabs_use_formal_ground_truth_only(client, seeded_project):
    project_id, unannotated = seeded_project
    positive = _upload(client, project_id, "formal-positive.jpg")
    negative = _upload(client, project_id, "formal-negative.jpg")
    app_module.write_annotation(project_id, positive["id"], [_box()], "annotated", annotation_scope=["fire"])
    app_module.write_annotation(project_id, negative["id"], [], "confirmed_empty", annotation_scope=["fire"])

    base = f"/api/v61/projects/{project_id}/materials"
    def listing(kind):
        response = client.get(
            base,
            params={"reader_view": "true", "page": "1", "page_size": "24", "sample_kind": kind},
        )
        assert response.status_code == 200, response.text
        return response.json()

    positive_page = listing("positive")
    negative_page = listing("negative")
    assert positive_page["total"] == 1
    assert [item["id"] for item in positive_page["items"]] == [positive["id"]]
    assert negative_page["total"] == 1
    assert [item["id"] for item in negative_page["items"]] == [negative["id"]]
    # An unannotated upload is neither a positive nor a confirmed negative.
    assert unannotated["id"] not in {item["id"] for item in positive_page["items"] + negative_page["items"]}

    positive_ids = client.get(
        base + "/ids",
        params={"sample_kind": "positive", "narrow": "true", "limit": "10"},
    )
    negative_ids = client.get(
        base + "/ids",
        params={"sample_kind": "negative", "narrow": "true", "limit": "10"},
    )
    assert positive_ids.status_code == 200, positive_ids.text
    assert negative_ids.status_code == 200, negative_ids.text
    assert positive_ids.json()["items"] == [positive["id"]]
    assert negative_ids.json()["items"] == [negative["id"]]

    positive_counts = client.get(base + "/annotation-counts", params={"sample_kind": "positive"})
    negative_counts = client.get(base + "/annotation-counts", params={"sample_kind": "negative"})
    assert positive_counts.status_code == 200, positive_counts.text
    assert negative_counts.status_code == 200, negative_counts.text
    assert positive_counts.json()["total"] == 1
    assert positive_counts.json()["annotated"] == 1
    assert negative_counts.json()["total"] == 1
    assert negative_counts.json()["confirmed_empty"] == 1

    frozen = client.post(
        f"/api/v60/projects/{project_id}/annotation-selections",
        json={"query": "", "labels": [], "annotation_state": "annotated",
              "image_ids": [], "excluded_image_ids": []},
    )
    assert frozen.status_code == 200, frozen.text
    assert frozen.json()["count"] == 1

    invalid = client.get(base, params={"sample_kind": "all"})
    assert invalid.status_code == 422


def test_historical_annotated_zero_box_is_positive_by_sample_kind_not_annotation_state(client, seeded_project):
    project_id, _ = seeded_project
    normal = _upload(client, project_id, "normal-positive.jpg")
    legacy = _upload(client, project_id, "historical-zero-box.jpg")
    app_module.write_annotation(project_id, normal["id"], [_box()], "annotated", annotation_scope=["fire"])
    app_module.write_annotation(project_id, legacy["id"], [_box()], "annotated", annotation_scope=["fire"])
    repository = app_module.material_store(project_id)
    repository.patch({legacy["id"]: {"box_count": 0, "annotated": True, "annotation_state": "annotated"}})

    base = f"/api/v61/projects/{project_id}/materials"
    positive = client.get(base, params={"reader_view": "true", "page": "1", "page_size": "24", "sample_kind": "positive"})
    assert positive.status_code == 200, positive.text
    assert [row["id"] for row in positive.json()["items"]] == [normal["id"]]

    ## The v60 public request has no sample_kind field. Dropping back to the
    ## annotated state would include the historical zero-box row, so the UI
    ## must fail closed instead of using that superset as a positive freeze.
    annotated_state = client.post(
        f"/api/v60/projects/{project_id}/annotation-selections",
        json={"query": "", "labels": [], "annotation_state": "annotated",
              "image_ids": [], "excluded_image_ids": []},
    )
    assert annotated_state.status_code == 200, annotated_state.text
    assert annotated_state.json()["count"] == 2
    schema = app_module.app.openapi()
    submission = schema["paths"]["/api/v60/projects/{project_id}/annotation-selections"]["post"]
    ref = submission["requestBody"]["content"]["application/json"]["schema"]["$ref"].split("/")[-1]
    assert set(schema["components"]["schemas"][ref]["properties"]) == {
        "labels", "query", "annotation_state", "previous_ref", "image_ids", "excluded_image_ids",
    }


def test_ai_review_candidate_is_exclusive_from_formal_positive_negative_and_unannotated_tabs(client, seeded_project):
    project_id, unannotated = seeded_project
    positive = _upload(client, project_id, "formal-positive-exclusive.jpg")
    negative = _upload(client, project_id, "formal-negative-exclusive.jpg")
    ai_candidate = _upload(client, project_id, "ai-candidate-review.jpg")
    app_module.write_annotation(project_id, positive["id"], [_box()], "annotated", annotation_scope=["fire"])
    app_module.write_annotation(project_id, negative["id"], [], "confirmed_empty", annotation_scope=["fire"])
    app_module.material_store(project_id).patch({ai_candidate["id"]: {"annotation_needs_review": True}})
    base = f"/api/v61/projects/{project_id}/materials"
    def listed(state):
        response=client.get(base,params={"reader_view":"true","page":"1","page_size":"24","annotation_state":state})
        assert response.status_code==200,response.text
        return [item["id"] for item in response.json()["items"]]
    assert listed("needs_review")==[ai_candidate["id"]]
    assert listed("unannotated")==[unannotated["id"]]
    assert listed("annotated")==[positive["id"]]
    for kind in ("positive","negative"):
        response=client.get(base,params={"reader_view":"true","page":"1","page_size":"24","sample_kind":kind})
        assert response.status_code==200,response.text
        ids=[item["id"] for item in response.json()["items"]]
        assert ai_candidate["id"] not in ids
    assert listed("annotated").count(ai_candidate["id"])==0


def test_formal_sample_kinds_reconcile_across_dataset_pages_projects_and_public_pool(client, seeded_project):
    project_id, unannotated = seeded_project
    other=client.post('/api/projects',json={'name':'isolated-other-project','description':'other','labels':[
        {'code':'fire','display_name':'明火'},{'code':'smoke','display_name':'烟雾'}]}).json()
    dataset_b=client.post(f'/api/projects/{project_id}/datasets',json={'name':'dataset-b','description':''}).json()['id']
    def upload(project,filename,dataset='default'):
        return _upload(client,project,filename,dataset)
    def formal_annotation(material,boxes=None,state=None):
        if state is None:
            (app_module.write_annotation(project_id,material['id'],[_box()],'annotated',annotation_scope=['fire'])
             if boxes is True else app_module.write_annotation(project_id,material['id'],[],'confirmed_empty',annotation_scope=['fire']))
        else:
            app_module.write_annotation(project_id,material['id'],boxes or [],state,annotation_scope=['fire'])
    p1_pos=[upload(project_id,'p1-pos-1.jpg'),upload(project_id,'p1-pos-2.jpg')]
    p1_neg=[upload(project_id,'p1-neg-1.jpg'),upload(project_id,'p1-neg-2.jpg'),upload(project_id,'p1-neg-3.jpg',dataset_b)]
    p1_pos_b=[upload(project_id,'p1-pos-b.jpg',dataset_b)]
    p1_ai=upload(project_id,'p1-ai-review.jpg')
    p1_draft=upload(project_id,'p1-zero-draft.jpg')
    for material in p1_pos+p1_pos_b: formal_annotation(material,True)
    for material in p1_neg: formal_annotation(material,False)
    app_module.write_annotation(project_id,p1_ai['id'],[_box()],'annotated',annotation_scope=['fire'])
    app_module.write_annotation(project_id,p1_draft['id'],[_box()],'annotated',annotation_scope=['fire'])
    store=app_module.material_store(project_id)
    store.patch({p1_ai['id']:{'annotation_needs_review':True},p1_draft['id']:{'box_count':0}})
    foreign_neg=upload(other['id'],'other-neg.jpg')
    app_module.write_annotation(other['id'],foreign_neg['id'],[],'confirmed_empty',annotation_scope=['fire'])
    base=f'/api/v61/projects/{project_id}/materials'
    def page(kind,dataset='default',number=1,size=1):
        response=client.get(base,params={'reader_view':'true','page':number,'page_size':size,
                                         'sample_kind':kind,'dataset_id':dataset})
        assert response.status_code==200,response.text
        return response.json()
    def ids(kind,dataset='default'):
        response=client.get(base+'/ids',params={'sample_kind':kind,'dataset_id':dataset,'narrow':'true','limit':'20'})
        assert response.status_code==200,response.text
        return response.json()['items']
    def counts(kind,dataset='default'):
        response=client.get(base+'/annotation-counts',params={'sample_kind':kind,'dataset_id':dataset})
        assert response.status_code==200,response.text
        return response.json()

    # Switching positive -> negative -> positive with dataset scope must keep the
    # server total and every page member exact, independent of prior requests.
    pos1=page('positive','default',1,1);pos2=page('positive','default',2,1)
    assert pos1['total']==pos2['total']==2
    assert {row['id'] for row in pos1['items']+pos2['items']}=={row['id'] for row in p1_pos}
    neg1=page('negative','default',1,1);neg2=page('negative','default',2,1)
    assert [neg1['total'],neg2['total']]==[2,2]
    assert {row['id'] for row in neg1['items']+neg2['items']}=={row['id'] for row in p1_neg[:2]}
    assert {row['id'] for row in page('positive','default',1,24)['items']}==set(ids('positive'))
    assert set(ids('negative'))=={row['id'] for row in p1_neg[:2]}
    for excluded in (unannotated['id'],p1_ai['id'],p1_draft['id']):
        assert excluded not in set(ids('positive'))|set(ids('negative'))
    assert counts('positive')['total']==2 and counts('positive')['annotated']==2
    assert counts('negative')['total']==2 and counts('negative')['confirmed_empty']==2

    # A different dataset is additive but strictly scoped: B has one positive
    # and one confirmed negative, and switching back does not retain B members.
    assert page('positive','default',1,24)['total']==2
    bneg=page('negative',dataset_b,1,24);bpos=page('positive',dataset_b,1,24)
    assert bneg['total']==1 and bpos['total']==1
    assert [row['id'] for row in bneg['items']]==[p1_neg[2]['id']]
    assert [row['id'] for row in bpos['items']]==[p1_pos_b[0]['id']]
    assert ids('negative',dataset_b)==[p1_neg[2]['id']]
    assert page('negative','default',1,24)['total']==2

    # A second project's formal negative is never visible through P's dataset
    # filter or ids/counts, while its own project view contains only that row.
    other_base=f"/api/v61/projects/{other['id']}/materials"
    other_neg=client.get(other_base,params={'reader_view':'true','page':1,'page_size':24,'sample_kind':'negative'})
    assert other_neg.status_code==200 and [row['id'] for row in other_neg.json()['items']]==[foreign_neg['id']]
    cross=client.get(base,params={'reader_view':'true','page':1,'page_size':24,'sample_kind':'negative','dataset_id':dataset_b})
    assert foreign_neg['id'] not in {row['id'] for row in cross.json()['items']}
    cross_ids=client.get(base+'/ids',params={'sample_kind':'negative','dataset_id':dataset_b,'narrow':'true','limit':'20'}).json()
    assert foreign_neg['id'] not in cross_ids['items']
