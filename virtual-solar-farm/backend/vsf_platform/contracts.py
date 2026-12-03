"""One declarative contract exports MCP and OpenAI function-tool schemas."""
import copy
import json
from pathlib import Path

from jsonschema import Draft202012Validator


def field(kind, description, *, optional=False, enum=None, **bounds):
    result=dict(type=[kind,'null'] if optional else kind,description=description,**bounds)
    if enum is not None:
        result['enum']=[*enum,*([None] if optional else [])]
    return result


def text(description, optional=False, enum=None):
    return field('string',description,optional=optional,enum=enum,maxLength=4000)


def array(description, *, optional=False, items=None, maximum=216):
    return field('array',description,optional=optional,items=items or text('Resource ID, e.g. INV-09.PV07'),minItems=1,maxItems=maximum)


def obj(properties, *, optional=False):
    return dict(type=['object','null'] if optional else 'object',properties=properties,
                required=list(properties),additionalProperties=False)


PLANT=text('Plant ID, e.g. plant-a')
DEVICE=text('Device ID, e.g. INV-09 or EMI-01')
INCIDENT=text('Incident ID returned by the platform, e.g. INC-0001')
START=text('ISO 8601 start including timezone, e.g. 2026-11-29T10:00:00+08:00')
END=text('ISO 8601 end including timezone; future telemetry is never returned')
LIMIT=field('integer','Maximum returned items, default 50',optional=True,minimum=1,maximum=50)
CURSOR=text('Opaque next_cursor from a preceding response; null for first page',True)
PAGE=dict(limit=LIMIT,cursor=CURSOR)
OPTIONAL_START={**START,'type':['string','null']}
OPTIONAL_END={**END,'type':['string','null']}
TYPES=['inverter','emi','meter','ess','optimizer','power_sensor','ac_distribution','logger']
DEFINITIONS=[
 ('get_plant_status','Use for the current plant power, energy, irradiance and open-incident overview.',dict(plant_id=PLANT)),
 ('list_devices','Use to discover valid device IDs and types before reading telemetry.',dict(plant_id=PLANT,type=text('Device type filter',True,TYPES),state=text('Readable device state filter',True),**PAGE)),
 ('get_device_realtime','Use to inspect one device, its operating state and sensor measurements.',dict(device_id=DEVICE)),
 ('get_inverter_strings','Use to compare all PV strings on an inverter and locate weak strings.',dict(inverter_id=text('Inverter ID, e.g. INV-09'))),
 ('rank_strings','Use to find the worst-performing strings before a diagnosis.',dict(plant_id=PLANT,metric=text('Ranking metric; default baseline_ratio',True,['baseline_ratio','peer_ratio','est_loss_today_kwh','power_kw','current_a']),order=text('Sort direction; default asc',True,['asc','desc']),**PAGE)),
 ('get_optimizers','Use to investigate module-level power and temperature on a string with optimizers.',dict(string_id=text('String ID, e.g. INV-12.PV03'))),
 ('query_history','Use to compare observed measurements over time; request at most 48 total points.',dict(ids=array('Up to 20 resource IDs',maximum=20),metrics=array('Numeric platform metric names',maximum=8),start_time=START,end_time=END,interval=text('Sampling interval',False,['5m','15m','1h','1d']),agg=text('Aggregation, default avg',True,['avg','min','max','last','sum']),window=text('Daily local time window, e.g. 10:00-15:00',True),comparable_only=field('boolean','Exclude non-comparable observations',optional=True))),
 ('get_energy_report','Use for observed hourly, daily, monthly or yearly energy and revenue.',dict(plant_id=PLANT,start_time=START,end_time=END,interval=text('Energy period',False,['1h','1d','1mo','1y']),**PAGE)),
 ('estimate_loss','Use to quantify yield and monetary loss before proposing maintenance.',dict(targets=array('Resource IDs to assess'),start_time=START,end_time=END,method=text('Loss estimation method',True,['peer_median','baseline']))),
 ('list_alarms','Use to inspect device-reported alarms; soiling may have no alarm.',dict(plant_id=PLANT,status=text('Alarm state',True,['active','cleared']),severity=text('Alarm severity',True,['critical','major','minor','warning']),device_id={**DEVICE,'type':['string','null']},start_time=OPTIONAL_START,end_time=OPTIONAL_END,**PAGE)),
 ('list_anomalies','Use to inspect platform rule detections and their linked incidents.',dict(plant_id=PLANT,status=text('Anomaly state',True,['open','closed']),start_time=OPTIONAL_START,end_time=OPTIONAL_END,**PAGE)),
 ('get_weather_forecast','Use before field work to assess rain and flight conditions; unknown values are null.',dict(plant_id=PLANT,hours=field('integer','Forecast horizon; default 6',optional=True,minimum=1,maximum=48))),
 ('list_assets','Use to select an available drone or cleaning robot with adequate battery.',dict(type=text('Asset type',True,['drone','cleaning_robot','crew']),**PAGE)),
 ('get_incident','Use to read incident evidence, hypotheses, linked work and decision timeline.',dict(incident_id=INCIDENT)),
 ('update_incident','Use to record diagnosis, ownership, outcome and status after reviewing evidence.',dict(incident_id=INCIDENT,status=text('Incident state',True,['open','investigating','awaiting_field','awaiting_approval','in_progress','resolved','closed']),assignee=text('Responsible AI role',True,['pe','ops','mgr']),hypotheses=array('Evidence-based candidate causes',optional=True,items=obj(dict(cause=text('Candidate cause'),confidence=field('number','Confidence',minimum=0,maximum=1)))),root_cause=obj(dict(cause=text('Confirmed cause'),evidence=array('Supporting task IDs or evidence references')),optional=True),est_loss_kwh=field('number','Estimated lost energy',optional=True,minimum=0),est_loss_value=field('number','Estimated monetary loss',optional=True,minimum=0))),
 ('log_step','Use to write a brief evidence or decision summary for the incident timeline.',dict(incident_id=INCIDENT,kind=text('Visible step kind',False,['trigger','thought','action','observation','decision','result']),text=text('One or two concise sentences describing evidence or a decision, not hidden internal reasoning'))),
 ('handoff','Use to transfer incident ownership and evidence to another AI role.',dict(incident_id=INCIDENT,to=text('Receiving role',False,['pe','ops','mgr']),type=text('Handoff purpose',False,['inspection_request','cleaning_proposal','work_order','report']),summary=text('Concise request or outcome'),payload=obj(dict(targets=array('Targets',optional=True),task_ids=array('Supporting tasks',optional=True),note=text('Additional handoff context',True)),optional=True),idempotency_key=text('Stable retry key for this handoff',True))),
 ('create_task','Use to request inspection or cleaning. Inspection is autonomous; cleaning waits for manager approval.',dict(type=text('Field task kind',False,['drone_inspection','robot_cleaning','crew_visit']),targets=array('Strings belonging to one inverter'),asset_id=text('Specific available asset, e.g. D-02 or R-09; null to allocate',True),incident_id={**INCIDENT,'type':['string','null']},reason=text('Evidence and purpose of the task'),priority=text('Priority; default medium',True,['low','medium','high']),scheduled_for=text('ISO time with timezone, null for immediate execution',True),idempotency_key=text('Stable key reused for retries of the same request',True))),
 ('get_task','Use to observe field-task progress and completed inspection/cleaning results.',dict(task_id=text('Task ID returned by create_task, e.g. T-0001'))),
 ('propose_command','Use to propose approved plant power control; first-version all-plant limits require human approval.',dict(type=text('Command type',False,['inverter_power_limit','ess_dispatch']),targets=array('Control targets; v1 power limits require [plant-a]'),params=obj(dict(limit_kw=field('number','All-plant power limit in kW',optional=True,minimum=0),limit_ratio=field('number','Fraction of AC rated capacity; use only one limit',optional=True,minimum=0,maximum=1),until=text('ISO expiry including timezone',True),mode=text('ESS mode, not supported in v1',True,['force_charge','force_discharge','auto']),power_kw=field('number','ESS power, not supported in v1',optional=True,minimum=0),target_soc=field('number','ESS target SOC',optional=True,minimum=0,maximum=1),duration_min=field('integer','ESS duration',optional=True,minimum=1))),reason=text('Operational reason'),incident_id={**INCIDENT,'type':['string','null']},expected_effect=obj(dict(saved_kwh=field('number','Estimated saved energy',minimum=0)),optional=True),idempotency_key=text('Stable command retry key',True))),
 ('get_command','Use to check approval, application and telemetry verification of a proposed command.',dict(command_id=text('Command ID, e.g. CMD-0001'))),
 ('list_approvals','Use to review pending work, evidence, costs and payback before a decision.',dict(status=text('Approval state; default pending',True,['pending','approved','rejected','expired']),**PAGE)),
 ('decide_approval','Use to approve or reject authorized work. AI manager cannot approve human-only requests.',dict(approval_id=text('Approval ID, e.g. APR-0001'),decision=text('Decision',False,['approve','reject']),comment=text('Decision explanation',True))),
]
DEFINITIONS.extend([
 ('search_history','Search visible historical incidents, tasks, tickets and approvals for comparable past cases.',dict(plant_id=PLANT,query=text('Text filter',True),device_id={**DEVICE,'type':['string','null']},start_time=OPTIONAL_START,end_time=OPTIONAL_END,**PAGE)),
 ('get_optimizer_findings','Read persisted daily optimizer findings; no future reviews are returned.',dict(plant_id=PLANT,day=text('MYT date YYYY-MM-DD; null for latest completed review',True),**PAGE)),
 ('rank_optimizers','Rank currently comparable module power ratios or temperature deltas.',dict(plant_id=PLANT,metric=text('Ranking metric',False,['peer_ratio','temp_delta_c']),**PAGE)),
 ('create_incident','Open an investigation from observed evidence when no automatic string incident exists.',dict(title=text('Investigation title'),targets=array('Related strings, devices or observed optimizer IDs'),assignee=text('Responsible role',True,['pe','ops','mgr']),trigger=obj(dict(kind=text('Trigger type, e.g. manual or daily_review'),id=text('Evidence record or event ID',True)),optional=True),idempotency_key=text('Stable retry key',True))),
 ('create_vendor_ticket','Submit a simulated hardware service request with existing evidence. No external message or warranty verdict.',dict(target=text('String or component ID'),incident_id={**INCIDENT,'type':['string','null']},symptom=text('Observed symptom'),evidence=array('Completed task ID, anomaly ID or optimizer:DEVICE@YYYY-MM-DD',maximum=20),idempotency_key=text('Stable retry key',True))),
 ('get_vendor_ticket','Read a simulated vendor request, published reply and future appointment already announced.',dict(ticket_id=text('Vendor ticket ID'))),
 ('request_isolation','Request temporary isolation of one string for virtual maintenance; manager approval required.',dict(target=text('One string ID'),incident_id={**INCIDENT,'type':['string','null']},reason=text('Maintenance reason'),duration_minutes=field('integer','Planned isolation duration',minimum=1,maximum=120),idempotency_key=text('Stable retry key',True))),
 ('decide_isolation','Approve or reject string isolation; only manager or human.',dict(isolation_id=text('Isolation ID'),decision=text('Decision',False,['approve','reject']),comment=text('Decision reason',True),idempotency_key=text('Stable retry key',True))),
 ('get_isolation','Read isolation approval, active interval and module replacement status.',dict(isolation_id=text('Isolation ID'))),
 ('complete_module_replacement','Record virtual replacement within active approved isolation; hardware evidence required, recovery must still be observed.',dict(isolation_id=text('Isolation ID'),module_id=text('Component ID e.g. INV-12.PV03.M14'),evidence=array('Existing hardware evidence references',maximum=20),idempotency_key=text('Stable retry key',True))),
 ('submit_report','Store an agent-authored report with an explicit observed-data cutoff.',dict(plant_id=PLANT,date=text('MYT report date YYYY-MM-DD'),content=text('Report Markdown content'),incident_ids=array('Linked incident IDs',optional=True),idempotency_key=text('Stable retry key',True))),
 ('list_reports','Read stored reports visible at the current replay time.',dict(plant_id=PLANT,start_date=text('Earliest report date YYYY-MM-DD',True),end_date=text('Latest report date YYYY-MM-DD',True),**PAGE)),
])
TOOLS={name:dict(name=name,description=description,inputSchema=obj(properties)) for name,description,properties in DEFINITIONS}
ROLE_NUMBERS={
    'pe':[1,2,3,4,5,6,7,8,9,10,11,14,15,16,17,19,20,21],
    'ops':[1,2,3,10,11,12,13,14,15,16,17,18,19],
    'mgr':[1,3,7,8,9,10,11,12,14,15,16,17,19,21,22,23],
}
ROLES={role:[DEFINITIONS[n-1][0] for n in numbers] for role,numbers in ROLE_NUMBERS.items()}
for role in ROLES:
    ROLES[role].extend(['search_history','get_optimizer_findings','rank_optimizers','create_incident','get_vendor_ticket','get_isolation','list_reports'])
    for tool in ('get_optimizers','get_weather_forecast','list_assets'):
        if tool not in ROLES[role]:ROLES[role].append(tool)
ROLES['ops'].extend(['create_vendor_ticket','request_isolation','complete_module_replacement'])
ROLES['mgr'].extend(['decide_isolation','submit_report'])


def fill_nullable(schema, value):
    if isinstance(value,dict) and 'properties' in schema:
        result=copy.deepcopy(value)
        for key,part in schema['properties'].items():
            if key not in result and isinstance(part.get('type'),list) and 'null' in part['type']:
                result[key]=None
            elif key in result:
                result[key]=fill_nullable(part,result[key])
        return result
    if isinstance(value,list) and 'items' in schema:
        return [fill_nullable(schema['items'],item) for item in value]
    return value


def validate_args(name,args):
    schema=TOOLS[name]['inputSchema']
    normalized=fill_nullable(schema,args)
    Draft202012Validator(schema).validate(normalized)
    return normalized


def export_contracts(directory):
    directory=Path(directory)
    directory.mkdir(parents=True,exist_ok=True)
    functions=[dict(type='function',name=name,description=tool['description'],parameters=tool['inputSchema'],strict=True) for name,tool in TOOLS.items()]
    (directory/'tools.json').write_text(json.dumps(functions,ensure_ascii=False,indent=2),encoding='utf-8')
    (directory/'roles.json').write_text(json.dumps(ROLES,indent=2),encoding='utf-8')
