import asyncio
import socket
import threading
import time

import httpx
import uvicorn
from agents.mcp import MCPServerStreamableHttp
from fastapi.testclient import TestClient

from vsf_platform.app import create_app
from vsf_platform.contracts import TOOLS,ROLES


def test_rest_auth_validation_and_protected_clock(history):
    settings,source=history
    with TestClient(create_app(settings,source)) as client:
        assert client.get('/api/v1/plants/plant-a/realtime').status_code==401
        pe={'Authorization':'Bearer test-pe'}
        response=client.get('/api/v1/devices/INV-09/realtime',headers=pe)
        assert response.status_code==200
        assert response.json()['data']['device_id']=='INV-09'
        denied=client.post('/admin/clock',json={'advance_minutes':60},headers=pe)
        assert denied.status_code==403
        bad=client.get('/api/v1/history',params={'ids':'INV-09','metrics':'ac_power_kw','start_time':'bad','end_time':'bad','interval':'5m'},headers=pe)
        assert bad.status_code==400
        aliases=client.get('/api/v1/plants/plant-a/energy',params={'from':'2026-11-26T00:00:00+08:00','to':'2026-11-29T09:45:00+08:00','interval':'1d'},headers=pe)
        assert aliases.status_code==200
        schema=client.get('/openapi.json').json()
        assert '/api/v1/tasks' in schema['paths']


def test_real_openai_sdk_lists_roles_and_calls_http_mcp(history):
    settings,source=history
    app=create_app(settings,source)
    sock=socket.socket()
    sock.bind(('127.0.0.1',0))
    port=sock.getsockname()[1]
    server=uvicorn.Server(uvicorn.Config(app,log_level='error'))
    thread=threading.Thread(target=server.run,kwargs={'sockets':[sock]},daemon=True)
    thread.start()
    deadline=time.monotonic()+30
    while not server.started and thread.is_alive() and time.monotonic()<deadline:
        time.sleep(.05)
    assert server.started
    async def check():
        for role in ['pe','ops','mgr']:
            async with MCPServerStreamableHttp(name=role,params={'url':f'http://127.0.0.1:{port}/mcp/{role}/',
                'headers':{'Authorization':'Bearer test-'+role},'timeout':20},client_session_timeout_seconds=20) as mcp:
                tools=await mcp.list_tools()
                assert {t.name for t in tools}==set(ROLES[role])
                result=await mcp.call_tool('get_device_realtime',{'device_id':'INV-09'})
                assert result.structuredContent['ok'] is True
                response=httpx.get(f'http://127.0.0.1:{port}/api/v1/devices/INV-09/realtime',headers={'Authorization':'Bearer test-'+role})
                assert result.structuredContent==response.json()
    try:
        asyncio.run(check())
        headers={'Authorization':'Bearer test-pe','Idempotency-Key':'incident-retry'}
        body={'title':'Inspect weak string','targets':['INV-09.PV07']}
        before=app.state.platform.db.read('SELECT coalesce(max(seq),0) AS seq FROM events')[0]['seq']
        first=httpx.post(f'http://127.0.0.1:{port}/api/v1/incidents',headers=headers,json=body)
        second=httpx.post(f'http://127.0.0.1:{port}/api/v1/incidents',headers=headers,json=body)
        assert first.status_code==201 and first.json()==second.json()
        with httpx.stream('GET',f'http://127.0.0.1:{port}/api/v1/events',params={'since':before},headers=headers,timeout=10) as response:
            assert response.status_code==200
            for line in response.iter_lines():
                if line.startswith('data: '):
                    import json
                    event=json.loads(line[6:])
                    assert event['seq']>before and event['type']=='incident.created'
                    break
    finally:
        server.should_exit=True
        thread.join(timeout=15)
        sock.close()
    assert not thread.is_alive()


def test_all_nested_tool_objects_are_strict():
    def inspect(node):
        if 'properties' in node:
            assert node['additionalProperties'] is False
            assert set(node['required'])==set(node['properties'])
            for child in node['properties'].values(): inspect(child)
        if 'items' in node: inspect(node['items'])
    for tool in TOOLS.values(): inspect(tool['inputSchema'])


def test_rest_idempotency_header_prevents_duplicate_dispatch(history):
    settings,source=history
    with TestClient(create_app(settings,source)) as client:
        headers={'Authorization':'Bearer test-ops','Idempotency-Key':'retry-flight'}
        body={'type':'drone_inspection','targets':['INV-09.PV07'],'reason':'inspect'}
        first=client.post('/api/v1/tasks',json=body,headers=headers)
        second=client.post('/api/v1/tasks',json=body,headers=headers)
        assert first.status_code==second.status_code==201
        assert first.json()['data']['task_id']==second.json()['data']['task_id']


def test_cancelled_cleaning_has_no_effect_and_role_cannot_use_other_endpoint(history):
    settings,source=history
    with TestClient(create_app(settings,source)) as client:
        ops={'Authorization':'Bearer test-ops'}; mgr={'Authorization':'Bearer test-mgr'}; human={'Authorization':'Bearer test-human'}
        task=client.post('/api/v1/tasks',json={'type':'robot_cleaning','targets':['INV-09.PV07'],'reason':'wash'},headers=ops).json()['data']
        assert client.post(f'/api/v1/approvals/{task["approval_id"]}/decision',json={'decision':'approve'},headers=mgr).status_code==403
        assert client.post(f'/api/v1/approvals/{task["approval_id"]}/decision',json={'decision':'approve'},headers=human).status_code==200
        assert client.post(f'/api/v1/tasks/{task["task_id"]}/cancel',json={},headers=ops).status_code==200
        assert client.post('/admin/clock',json={'advance_minutes':20},headers=human).status_code==200
        row=client.get('/api/v1/devices/INV-09/strings',headers={'Authorization':'Bearer test-pe'}).json()['data']['items'][6]
        assert row['current_a']==6.4
        response=client.post('/mcp/mgr/',headers=ops,json={'jsonrpc':'2.0','id':1,'method':'initialize','params':{}})
        assert response.status_code==403


def test_external_runtime_publishes_only_own_agent_status(history):
    settings,source=history
    with TestClient(create_app(settings,source)) as client:
        pe={'Authorization':'Bearer test-pe'}
        assert client.post('/api/v1/agents/pe/status',headers=pe,json={'status':'thinking'}).status_code==200
        assert client.post('/api/v1/agents/mgr/status',headers=pe,json={'status':'thinking'}).status_code==403


def test_end_of_data_pauses_and_reports_playback_state(history):
    settings,source=history
    end=source.end
    with TestClient(create_app(settings,source)) as client:
        response=client.post('/admin/clock',headers={'Authorization':'Bearer test-human'},json={'advance_minutes':1000})
        assert response.status_code==200 and response.json()['data']['paused']
        playback=client.get('/health').json()['playback']
        assert playback['end_of_data'] and playback['paused']
