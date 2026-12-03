from fastapi.testclient import TestClient
from vsf_platform.app import create_app
from vsf_platform.contracts import TOOLS,ROLES


def test_new_rest_routes_share_mcp_business_paths_and_permissions(history):
    settings,source=history
    with TestClient(create_app(settings,source)) as client:
        platform=client.app.state.platform
        pe={'Authorization':'Bearer test-pe','Idempotency-Key':'new-incident'}
        body=dict(title='Investigate module',targets=['INV-12.PV03.M14'])
        first=client.post('/api/v1/incidents',headers=pe,json=body)
        assert first.status_code==201
        result=platform.call('pe','create_incident',dict(**body,idempotency_key='new-incident'))
        assert first.json()==result
        for path,args,tool in [('/api/v1/history/search',dict(plant_id='plant-a'),'search_history'),
                               ('/api/v1/plants/plant-a/optimizers/findings',{},'get_optimizer_findings'),
                               ('/api/v1/plants/plant-a/optimizers/ranking',{'metric':'peer_ratio'},'rank_optimizers'),
                               ('/api/v1/reports',dict(plant_id='plant-a'),'list_reports')]:
            response=client.get(path,headers=pe,params=args)
            assert response.status_code==200,(path,response.text)
            assert response.json()==platform.call('pe',tool,dict(plant_id='plant-a',**{k:v for k,v in args.items() if k!='plant_id'}))
        isolation=dict(target='INV-12.PV03',reason='safe maintenance',duration_minutes=60)
        denied=client.post('/api/v1/isolations',headers=pe,json=isolation)
        assert denied.status_code==403
        created=client.post('/api/v1/isolations',headers={'Authorization':'Bearer test-ops'},json=isolation)
        assert created.status_code in (200,201)
        identity=created.json()['data']['isolation_id']
        assert client.post('/api/v1/isolations/'+identity+'/decision',headers={'Authorization':'Bearer test-ops'},json={'decision':'approve'}).status_code==403
        assert client.post('/api/v1/isolations/'+identity+'/decision',headers={'Authorization':'Bearer test-mgr'},json={'decision':'approve'}).status_code==200
        report=dict(plant_id='plant-a',date='2026-11-29',content='Maintenance pending observed recovery.')
        assert client.post('/api/v1/reports',headers=pe,json=report).status_code==403
        assert client.post('/api/v1/reports',headers={'Authorization':'Bearer test-mgr'},json=report).status_code in (200,201)


def test_excluded_apis_and_modes_remain_absent_and_schemas_strict(history):
    settings,source=history
    with TestClient(create_app(settings,source)) as client:
        paths=client.get('/openapi.json').json()['paths']
        for path in ('/api/v1/plants/{plant_id}/weather/current','/api/v1/plants/{plant_id}/weather/history','/api/v1/vendors'):
            assert path not in paths
    assert 'mode' not in TOOLS['create_task']['inputSchema']['properties']
    assert not {'get_vendors','get_asset_warranty'} & set(TOOLS)
    assert 'decide_isolation' not in ROLES['ops']
