from fastapi.testclient import TestClient
from vsf_platform.app import create_app


def test_baseline_endpoint_returns_same_comparisons_and_requires_auth(history):
    settings,source=history
    with TestClient(create_app(settings,source)) as client:
        path='/api/v1/devices/INV-09/baseline'
        assert client.get(path).status_code==401
        headers={'Authorization':'Bearer test-pe'}
        response=client.get(path,headers=headers)
        assert response.status_code==200
        current=client.get('/api/v1/devices/INV-09/realtime',headers=headers).json()['data']
        assert response.json()['data']['baseline']==current['baseline']
        assert response.json()['data']['delta']==current['delta']
        plant=client.get('/api/v1/plants/plant-a/realtime',headers=headers).json()['data']
        assert 'baseline' in plant and 'delta' in plant


def test_history_records_endpoint_is_bounded_and_does_not_create_agent_tasks(history):
    from types import SimpleNamespace
    settings,source=history
    app=create_app(settings,source)
    with TestClient(app) as client:
        seen=[]
        source.bundle=SimpleNamespace(history_at=lambda at:seen.append(at) or {'hist_work_orders':[{'id':'historical'}]})
        try:
            response=client.get('/api/v1/plants/plant-a/history-records',headers={'Authorization':'Bearer test-mgr'})
            assert response.status_code==200
            assert response.json()['data']['hist_work_orders'][0]['id']=='historical'
            assert seen==[settings.clock_start]
            assert app.state.platform._objects('tasks')==[]
            assert client.get('/api/v1/plants/missing/history-records',headers={'Authorization':'Bearer test-mgr'}).status_code==404
        finally:source.bundle=None
