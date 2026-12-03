"""FastAPI and standard Streamable HTTP MCP over the same platform services."""
import asyncio
import hmac
import inspect
import hashlib
import json
import logging
import socket
from contextlib import AsyncExitStack, asynccontextmanager, suppress

from fastapi import FastAPI, Request, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings

from .clock import iso, timestamp
from .config import Settings
from .contracts import ROLES, TOOLS
from .service import Fault, Platform

STATUS={'invalid_argument':400,'not_allowed':403,'not_found':404,'conflict':409,'not_supported':422,'upstream_unavailable':503}
logger=logging.getLogger(__name__)


def error_response(code,message,status=None,hint='Check credentials and request arguments.'):
    return JSONResponse(dict(ok=False,error=dict(code=code,message=message,hint=hint)),status_code=status or STATUS[code])


def create_app(settings=None,source=None):
    settings=settings or Settings.from_env()
    if set(settings.tokens)!={'pe','ops','mgr','human'} or len(set(settings.tokens.values()))!=4 or not all(settings.tokens.values()):
        raise ValueError('Configure four distinct nonempty role tokens; run python -m vsf_platform init first.')
    managers=[]
    hosts=['127.0.0.1:*','localhost:*',socket.gethostname()+':*']
    with suppress(OSError): hosts.extend(address+':*' for address in socket.gethostbyname_ex(socket.gethostname())[2])
    import os
    hosts.extend(value.strip() for value in os.getenv('VSF_ALLOWED_HOSTS','').split(',') if value.strip())

    @asynccontextmanager
    async def lifespan(app):
        platform=await asyncio.to_thread(Platform,settings,source)
        app.state.platform=platform
        def tick():
            with platform.lock: platform.advance_to(platform.now())
        async def worker():
            while True:
                try:
                    if app.state.worker_error is None: await asyncio.to_thread(tick)
                except Exception:
                    logger.exception('Replay worker failed')
                    app.state.worker_error='Replay worker failed; check server logs.'
                    platform.clock.set(paused=True)
                await asyncio.sleep(.25)
        async with AsyncExitStack() as stack:
            for manager in managers: await stack.enter_async_context(manager.run())
            task=asyncio.create_task(worker())
            try:
                yield
            finally:
                task.cancel()
                with suppress(asyncio.CancelledError): await task
                # Wait for an in-flight synchronous operation before closing owned handles.
                def close():
                    with platform.lock:
                        platform.close()
                        platform.source.close()
                await asyncio.to_thread(close)

    app=FastAPI(title='Virtual Solar Farm Platform',version='0.1.0',lifespan=lifespan)
    app.state.worker_error=None

    @app.middleware('http')
    async def authenticate(request,call_next):
        if request.url.path in {'/health','/docs','/openapi.json','/redoc'}:
            return await call_next(request)
        if app.state.worker_error is not None:
            return error_response('upstream_unavailable','Replay paused after an internal failure; inspect logs and restart the server.')
        authorization=request.headers.get('Authorization','')
        supplied=authorization[7:] if authorization.startswith('Bearer ') else ''
        role=next((r for r,token in settings.tokens.items() if hmac.compare_digest(token,supplied)),None)
        if not role:
            return error_response('not_allowed','A valid Bearer credential is required.',401)
        request.state.role=role
        if request.url.path.startswith('/admin') and role!='human':
            return error_response('not_allowed','Operator endpoints require human authorization.')
        if request.url.path.startswith('/mcp/'):
            requested=request.url.path.split('/')[2]
            if requested not in ROLES or role!=requested:
                return error_response('not_allowed','Credential does not match this MCP role endpoint.')
        content_length=request.headers.get('content-length')
        if content_length and (not content_length.isdigit() or int(content_length)>1024*1024):
            return error_response('invalid_argument','Request body exceeds 1 MiB.',413)
        return await call_next(request)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request,error):
        return error_response('invalid_argument','Missing or malformed request fields.',hint='Check the OpenAPI or MCP input schema.')

    @app.exception_handler(Fault)
    async def domain_error(request,error):
        return error_response(error.code,error.message,hint=error.hint)

    @app.exception_handler(json.JSONDecodeError)
    async def invalid_json(request,error):
        return error_response('invalid_argument','Request body must be valid JSON.')

    @app.get('/health')
    async def health():
        platform=app.state.platform
        return dict(ok=app.state.worker_error is None,status='ready' if app.state.worker_error is None else 'paused_error',
                    playback=dict(time=iso(platform.now()),paused=platform.clock.paused,speed=platform.clock.speed,
                                  data_end=iso(platform.source.end),end_of_data=platform.position>=platform.source.end))

    def mount_mcp(role):
        server=Server('Virtual Solar Farm '+role)
        @server.list_tools()
        async def list_tools():
            return [types.Tool(**TOOLS[name]) for name in ROLES[role]]
        @server.call_tool(validate_input=False)
        async def call_tool(name,arguments):
            result=await asyncio.to_thread(app.state.platform.call,role,name,arguments)
            return types.CallToolResult(content=[types.TextContent(type='text',text=json.dumps(result,separators=(',',':')))],
                                        structuredContent=result,isError=not result['ok'])
        manager=StreamableHTTPSessionManager(server,json_response=True,stateless=True,
            security_settings=TransportSecuritySettings(enable_dns_rebinding_protection=True,allowed_hosts=hosts))
        managers.append(manager)
        app.mount('/mcp/'+role,manager.handle_request)
    for role in ROLES: mount_mcp(role)

    def register(method,path,tool,aliases=None):
        aliases=aliases or {}
        schema=TOOLS[tool]['inputSchema']
        path_fields=[part[1:-1] for part in path.split('/') if part.startswith('{')]
        async def endpoint(request:Request,**values):
            if method in {'POST','PATCH'}:
                try: args=await request.json()
                except (ValueError,json.JSONDecodeError): return error_response('invalid_argument','Body must be JSON.')
                if not isinstance(args,dict): return error_response('invalid_argument','Body must be a JSON object.')
            else:
                args=dict(request.query_params)
                if 'from' in args: args['start_time']=args.pop('from')
                if 'to' in args: args['end_time']=args.pop('to')
                try:
                    for key,value in list(args.items()):
                        part=schema['properties'].get(key,{})
                        kind=part.get('type'); kind=kind[0] if isinstance(kind,list) else kind
                        if kind=='integer': args[key]=int(value)
                        elif kind=='number': args[key]=float(value)
                        elif kind=='boolean':
                            if value.lower() not in {'true','false'}: raise ValueError('Expected true/false')
                            args[key]=value.lower()=='true'
                        elif kind=='array': args[key]=value.split(',')
                except ValueError:
                    return error_response('invalid_argument','Invalid query parameter type.')
            for key in ['agent','from']:
                if key in args and key not in schema['properties']:
                    if args[key]!=request.state.role: return error_response('not_allowed','Cannot impersonate another agent.')
                    args.pop(key)
            if request.headers.get('Idempotency-Key') and 'idempotency_key' in schema['properties']:
                if args.get('idempotency_key') and args['idempotency_key']!=request.headers['Idempotency-Key']:
                    return error_response('invalid_argument','Header and body idempotency keys disagree.')
                args['idempotency_key']=request.headers['Idempotency-Key']
            args.update({aliases.get(key,key):request.path_params[key] for key in path_fields})
            result=await asyncio.to_thread(app.state.platform.call,request.state.role,tool,args)
            status=201 if method=='POST' and tool in {'create_task','propose_command','handoff','log_step'} else 200
            return JSONResponse(result,status_code=status if result['ok'] else STATUS[result['error']['code']])
        parameters=[inspect.Parameter('request',inspect.Parameter.POSITIONAL_OR_KEYWORD,annotation=Request)]
        parameters.extend(inspect.Parameter(name,inspect.Parameter.KEYWORD_ONLY,annotation=str) for name in path_fields)
        if method=='GET':
            mapped={aliases.get(k,k) for k in path_fields}
            for name,part in schema['properties'].items():
                if name not in mapped:
                    optional=isinstance(part.get('type'),list) and 'null' in part['type']
                    # The energy/history contract also accepts the MD's from/to aliases.
                    optional=optional or name in {'start_time','end_time'}
                    parameters.append(inspect.Parameter(name,inspect.Parameter.KEYWORD_ONLY,annotation=str|None if optional else str,
                        default=Query(None if optional else ...,description=part.get('description',''))))
        endpoint.__signature__=inspect.Signature(parameters)
        extra={'requestBody':{'required':True,'content':{'application/json':{'schema':schema}}}} if method!='GET' else None
        app.add_api_route('/api/v1'+path,endpoint,methods=[method],name=tool,openapi_extra=extra)

    routes=[
        ('GET','/plants/{plant_id}/realtime','get_plant_status'),('GET','/plants/{plant_id}/devices','list_devices'),
        ('GET','/devices/{device_id}/realtime','get_device_realtime'),('GET','/devices/{device_id}/strings','get_inverter_strings',{'device_id':'inverter_id'}),
        ('GET','/plants/{plant_id}/strings/ranking','rank_strings'),('GET','/strings/{string_id}/optimizers','get_optimizers'),
        ('GET','/history','query_history'),('GET','/plants/{plant_id}/energy','get_energy_report'),('POST','/analytics/loss','estimate_loss'),
        ('GET','/alarms','list_alarms'),('GET','/analytics/anomalies','list_anomalies'),('GET','/plants/{plant_id}/weather/forecast','get_weather_forecast'),
        ('GET','/assets','list_assets'),('GET','/incidents/{incident_id}','get_incident'),('PATCH','/incidents/{incident_id}','update_incident'),
        ('POST','/incidents/{incident_id}/steps','log_step'),('POST','/incidents/{incident_id}/handoffs','handoff'),
        ('POST','/tasks','create_task'),('GET','/tasks/{task_id}','get_task'),('POST','/commands','propose_command'),
        ('GET','/commands/{command_id}','get_command'),('GET','/approvals','list_approvals'),('POST','/approvals/{approval_id}/decision','decide_approval'),
        ('GET','/history/search','search_history'),
        ('GET','/plants/{plant_id}/optimizers/findings','get_optimizer_findings'),
        ('GET','/plants/{plant_id}/optimizers/ranking','rank_optimizers'),
        ('POST','/vendor-tickets','create_vendor_ticket'),('GET','/vendor-tickets/{ticket_id}','get_vendor_ticket'),
        ('POST','/isolations','request_isolation'),('GET','/isolations/{isolation_id}','get_isolation'),
        ('POST','/isolations/{isolation_id}/decision','decide_isolation'),
        ('POST','/isolations/{isolation_id}/replacement','complete_module_replacement'),
        ('POST','/reports','submit_report'),('GET','/reports','list_reports')]
    for route in routes: register(*route)

    @app.get('/api/v1/approvals/{approval_id}')
    async def approval_detail(request:Request,approval_id:str):
        platform=app.state.platform
        def read():
            with platform.lock:
                platform.advance_to(platform.now())
                return dict(ok=True,summary='Approval authority and status.',as_of=iso(platform.now()),data=platform._object('approvals',approval_id))
        return await asyncio.to_thread(read)

    @app.get('/api/v1/devices/{device_id}/baseline')
    async def device_baseline(request:Request,device_id:str):
        result=await asyncio.to_thread(app.state.platform.call,request.state.role,'get_device_realtime',dict(device_id=device_id))
        if not result['ok']:return JSONResponse(result,status_code=STATUS[result['error']['code']])
        row=result['data']
        return dict(ok=True,summary='Historical reference and current comparison.',as_of=result['as_of'],
            data=dict(device_id=device_id,as_of=row['as_of'],baseline=row.get('baseline'),delta=row.get('delta')))

    @app.get('/api/v1/plants/{plant_id}/history-records')
    async def historical_records(request:Request,plant_id:str):
        platform=app.state.platform
        def read():
            with platform.lock:
                platform._plant(plant_id)
                at=platform.now()
                bundle=getattr(platform.source,'bundle',None)
                records=bundle.history_at(at) if bundle else {}
                return dict(ok=True,summary='Historical source records, not actions performed by the current agents.',
                    as_of=iso(at),data=records)
        return await asyncio.to_thread(read)

    @app.get('/api/v1/plants')
    async def plants(request:Request):
        return dict(ok=True,summary='1 plant available.',as_of=iso(app.state.platform.now()),data=dict(items=[app.state.platform.plant_info()]))

    @app.get('/api/v1/plants/{plant_id}')
    async def plant(request:Request,plant_id:str):
        app.state.platform._plant(plant_id)
        return dict(ok=True,summary='Plant metadata.',as_of=iso(app.state.platform.now()),data=app.state.platform.plant_info())

    @app.get('/api/v1/devices/{device_id}')
    async def device(request:Request,device_id:str):
        return dict(ok=True,summary='Device metadata.',as_of=iso(app.state.platform.now()),data=app.state.platform._resource(device_id))

    @app.get('/api/v1/strings/{string_id}')
    async def string(request:Request,string_id:str):
        meta=app.state.platform._resource(string_id,'string')
        value=app.state.platform._realtime(string_id)
        value.update(meta)
        value['optimizers']=[r['device_id'] for r in app.state.platform.resources.values() if r.get('parent_id')==string_id]
        return dict(ok=True,summary='String metadata and telemetry.',as_of=value['as_of'],data=value)

    @app.get('/api/v1/plants/{plant_id}/devices/realtime')
    async def batch_devices(request:Request,plant_id:str,type:str='inverter'):
        platform=app.state.platform
        allowed=platform.call(request.state.role,'list_devices',dict(plant_id=plant_id,type=type))
        if not allowed['ok']: return JSONResponse(allowed,status_code=STATUS[allowed['error']['code']])
        rows=[]
        for meta in allowed['data']['items']:
            result=platform.call(request.state.role,'get_device_realtime',dict(device_id=meta['device_id']))
            if result['ok']: rows.append(result['data'])
        return dict(ok=True,summary=f'{len(rows)} observed devices.',as_of=iso(platform.now()),data=dict(items=rows))

    @app.get('/api/v1/alarms/{alarm_id}')
    async def alarm(request:Request,alarm_id:str):
        return dict(ok=True,summary='Alarm detail.',as_of=iso(app.state.platform.now()),data=app.state.platform._object('alarms',alarm_id))

    @app.get('/api/v1/incidents')
    async def incidents(request:Request,status:str|None=None,assignee:str|None=None,limit:int=50,cursor:str|None=None):
        platform=app.state.platform
        if not 1<=limit<=50: return error_response('invalid_argument','limit must be 1-50.')
        rows=[r for r in platform._objects('incidents') if (not status or r['status']==status) and (not assignee or r['assignee']==assignee)]
        return dict(ok=True,summary=f'{len(rows)} incidents.',as_of=iso(platform.now()),data=platform._page(rows,dict(limit=limit,cursor=cursor)))

    @app.post('/api/v1/incidents')
    async def create_incident(request:Request):
        args=await request.json(); platform=app.state.platform
        if not isinstance(args,dict):return error_response('invalid_argument','Body must be a JSON object.')
        if request.headers.get('Idempotency-Key'):
            if args.get('idempotency_key') and args['idempotency_key']!=request.headers['Idempotency-Key']:
                return error_response('invalid_argument','Header and body idempotency keys disagree.')
            args['idempotency_key']=request.headers['Idempotency-Key']
        result=await asyncio.to_thread(platform.call,request.state.role,'create_incident',args)
        return JSONResponse(result,status_code=201 if result['ok'] else STATUS[result['error']['code']])

    @app.post('/api/v1/agents/{agent}/status')
    async def agent_status(request:Request,agent:str):
        if agent not in ROLES or request.state.role not in {agent,'human'}:
            return error_response('not_allowed','Only the matching role or operator may publish agent status.')
        body=await request.json()
        if not isinstance(body,dict) or set(body)-{'status','incident_id'} or body.get('status') not in {'idle','thinking','walking','waiting'}:
            return error_response('invalid_argument','Use status idle, thinking, walking or waiting; optional incident_id.')
        platform=app.state.platform
        with platform.lock,platform.db.transaction():
            if body.get('incident_id'): platform._object('incidents',body['incident_id'])
            seq=platform._event('agent.status',dict(agent=agent,status=body['status']),body.get('incident_id'))
        return dict(ok=True,summary='Agent status published.',as_of=iso(platform.now()),data=dict(seq=seq))

    @app.post('/api/v1/tasks/{task_id}/cancel')
    async def cancel_task(request:Request,task_id:str):
        platform=app.state.platform
        with platform.lock,platform.db.transaction():
            task=platform._object('tasks',task_id)
            if request.state.role not in {'human',task['created_by']}: return error_response('not_allowed','Only the creator or human can cancel this task.')
            if task['status'] in {'completed','failed'}: return error_response('conflict','Task has already finished.')
            task['status']='cancelled'; platform._save('tasks',task)
            if task.get('approval_id'):
                approval=platform._object('approvals',task['approval_id'])
                if approval['status']=='pending':
                    approval.update(status='rejected',decision=dict(by=request.state.role,decision='reject',comment='Task cancelled',decided_at=iso(platform.now())))
                    platform._save('approvals',approval)
            platform._event('task.failed',dict(task_id=task_id,status='cancelled'),task['incident_id'])
        return dict(ok=True,summary='Task cancelled.',as_of=iso(platform.now()),data=task)

    @app.get('/api/v1/events')
    async def events(request:Request,plant_id:str='plant-a',since:int=0):
        platform=app.state.platform; platform._plant(plant_id)
        if since<0: return error_response('invalid_argument','since must be nonnegative.')
        async def stream():
            sequence=since
            while not await request.is_disconnected():
                rows=await asyncio.to_thread(platform.db.events_since,sequence)
                if rows:
                    for event in rows:
                        sequence=event['seq']
                        yield f'id: {sequence}\nevent: {event["type"]}\ndata: {json.dumps(event)}\n\n'
                else:
                    yield ': heartbeat\n\n'
                    await asyncio.sleep(1)
        return StreamingResponse(stream(),media_type='text/event-stream',headers={'Cache-Control':'no-cache','X-Accel-Buffering':'no'})

    @app.post('/admin/clock')
    async def operator_clock(request:Request):
        body=await request.json(); platform=app.state.platform
        if not isinstance(body,dict) or set(body)-{'advance_minutes','set_time','speed','paused'}:
            return error_response('invalid_argument','Unknown clock setting.')
        def change():
            with platform.lock:
                target=timestamp(body['set_time']) if body.get('set_time') else platform.now()+int(body.get('advance_minutes',0))*60
                platform.advance_to(target)
                platform.clock.set(speed=body.get('speed'),paused=body.get('paused'))
                return dict(time=iso(platform.now()),speed=platform.clock.speed,paused=platform.clock.paused,data_end=iso(platform.source.end))
        try: data=await asyncio.to_thread(change)
        except (ValueError,TypeError) as error: return error_response('invalid_argument',str(error))
        return dict(ok=True,summary='Operator clock updated.',as_of=data['time'],data=data)

    return app
