import argparse
import json
import secrets
from pathlib import Path
import sqlite3


def reset_database(path):
    from .checkpoint import DatabaseLease
    with DatabaseLease(path):
        _reset_database(path)


def _reset_database(path):
    """Operator-only offline reset; preserve credentials, source files and sequence counter."""
    path=Path(path)
    if not path.is_file(): raise ValueError('Database does not exist.')
    owned={'vendor_tickets','isolations','reports','meta','events','incidents','tasks','commands','approvals','anomalies','alarms','tool_calls',
           'idempotency','incident_timeline','baseline_daily','effect_energy','inverter_5m','string_5m','emi_5m','meter_5m',
           'ess_5m','acd_5m','optimizer_5m'}
    connection=sqlite3.connect(path)
    try:
        tables={r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        if not tables<=owned or 'meta' not in tables or not connection.execute("SELECT 1 FROM meta WHERE key='source_identity'").fetchone():
            raise ValueError('Refusing to reset an unrecognized platform database.')
        with connection:
            for table in sorted(tables): connection.execute(f'DELETE FROM "{table}"')
            connection.execute("INSERT INTO meta VALUES('source_identity','null')")
            # NULL means the next run may choose a new input dataset.
    finally:
        connection.close()


def main():
    from dotenv import load_dotenv
    load_dotenv()
    parser=argparse.ArgumentParser(description='Virtual Solar Farm platform')
    parser.add_argument('command',choices=['init','serve','export-contracts','reset','checkpoint','restore'],nargs='?',default='serve')
    parser.add_argument('--yes',action='store_true',help='Confirm an offline reset after stopping the server')
    parser.add_argument('--checkpoint-dir',type=Path,help='New snapshot directory for checkpoint; existing snapshot for restore')
    parser.add_argument('--runtime',type=Path,help='Sanitized JSON companion exported by the stopped external agent runtime')
    parser.add_argument('--require-runtime',action='store_true',help='Reject snapshots without a matching external runtime companion')
    parser.add_argument('--at',default='2026-12-05T09:45:00+08:00',help='Required checkpoint replay time (MYT)')
    args=parser.parse_args()
    if args.command=='init':
        path=Path('var/credentials.json')
        path.parent.mkdir(parents=True,exist_ok=True)
        if path.exists():
            print('Credentials already exist; left unchanged.')
        else:
            path.write_text(json.dumps({r:secrets.token_urlsafe(32) for r in ['pe','ops','mgr','human']},indent=2))
            print('Created var/credentials.json. Share only the matching AI role token; keep human token with the operator.')
    elif args.command in {'checkpoint','restore'}:
        if not args.checkpoint_dir:parser.error('--checkpoint-dir is required')
        if args.command=='restore' and not args.yes:parser.error('Stop the service and external agents, then use restore --yes.')
        from .checkpoint import save_checkpoint,restore_checkpoint
        from .clock import timestamp
        from .config import Settings
        try:
            if args.command=='checkpoint':
                result=save_checkpoint(Settings.from_env().database,args.checkpoint_dir,args.runtime,args.require_runtime,timestamp(args.at))
            else:result=restore_checkpoint(Settings.from_env().database,args.checkpoint_dir,args.require_runtime)
        except (ValueError,OSError) as error:parser.error(str(error))
        print(json.dumps(result,indent=2))
    elif args.command=='reset':
        if not args.yes: parser.error('Stop the server, then use reset --yes to clear this run. Raw input and credentials are preserved.')
        from .config import Settings
        reset_database(Settings.from_env().database)
        print('Cleared platform run state; raw input and credentials preserved. Restart to replay.')
    elif args.command=='export-contracts':
        from .contracts import export_contracts
        export_contracts('agent-tools')
        print('Wrote agent-tools/tools.json and roles.json.')
    else:
        import uvicorn
        from .app import create_app
        from .config import Settings
        settings=Settings.from_env()
        uvicorn.run(create_app(settings),host=settings.host,port=settings.port)


if __name__=='__main__':
    main()
