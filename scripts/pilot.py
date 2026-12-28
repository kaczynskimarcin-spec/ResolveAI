"""Private pilot lifecycle: isolated empty database, migrations, backup and restore."""
import argparse
from datetime import datetime, timezone
import getpass
from hashlib import sha256,file_digest
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
from uuid import uuid4

import psycopg
from psycopg import sql
from dotenv import dotenv_values
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.config import get_database_url

ROOT=Path(__file__).resolve().parents[1]
ENV=ROOT/'.env.pilot'
RUNTIME=ROOT/'var'/'pilot'
MARKER='ResolveAI operational pilot v1'


def private(path):
    if os.name=='nt':
        rights=':(OI)(CI)F' if path.is_dir() else ':F'
        result=subprocess.run(['icacls',str(path),'/inheritance:r','/grant:r',getpass.getuser()+rights],capture_output=True)
        if result.returncode:raise RuntimeError('Cannot restrict the private file ACL')
    else:path.chmod(0o700 if path.is_dir() else 0o600)


def protected_environment():
    relative=str(ENV.relative_to(ROOT))
    tracked=subprocess.check_output(['git','ls-files','--',relative],cwd=ROOT)
    ignored=subprocess.run(['git','check-ignore',relative],cwd=ROOT,capture_output=True)
    if tracked.strip() or ignored.returncode:raise RuntimeError('Pilot environment must be ignored and untracked')


def configuration():
    protected_environment()
    if not ENV.exists():raise RuntimeError('Initialize the pilot first')
    values={key:value for key,value in dotenv_values(ENV).items() if value is not None}
    target=make_url(values['DATABASE_URL'])
    validate_url(target)
    return values,target


def migration_url(values,target):
    migration=make_url(values['MIGRATION_DATABASE_URL']).set(database=target.database)
    if migration.username==target.username or migration.host!=target.host or migration.port!=target.port:
        raise RuntimeError('Migrations require a separate login on the same local PostgreSQL')
    return migration


def validate_url(target):
    source=get_database_url()
    if (target.host not in {'localhost','127.0.0.1','::1'} or target.drivername!='postgresql+psycopg'
        or not re.fullmatch(r'resolveai_pilot(?:_[a-z0-9_]{1,48})?',target.database or '')
        or target.database==source.database or target.username==source.username):
        raise RuntimeError('Pilot requires a separate local database and database login')


def admin_connection():
    source=get_database_url()
    return psycopg.connect(host=source.host,port=source.port or 5432,dbname='postgres',user='n8n',password=os.environ['POSTGRES_PASSWORD'],autocommit=True)


def provision(target,migration):
    validate_url(target)
    with admin_connection() as connection:
        for account in (target,migration):
            role=connection.execute('SELECT rolsuper,rolcreatedb,rolcreaterole FROM pg_roles WHERE rolname=%s',(account.username,)).fetchone()
            if role and any(role):raise RuntimeError('Pilot logins must not have cluster administration privileges')
            if not role:
                connection.execute(sql.SQL('CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD {}').format(sql.Identifier(account.username),sql.Literal(account.password)))
        record=connection.execute("SELECT shobj_description(oid,'pg_database'),pg_get_userbyid(datdba) FROM pg_database WHERE datname=%s",(target.database,)).fetchone()
        if record and (record[0]!=MARKER or record[1] not in {target.username,migration.username}):raise RuntimeError('Existing database is not this managed pilot; refusing changes')
        if not record:
            connection.execute(sql.SQL('CREATE DATABASE {} OWNER {}').format(sql.Identifier(target.database),sql.Identifier(migration.username)))
            connection.execute(sql.SQL('COMMENT ON DATABASE {} IS {}').format(sql.Identifier(target.database),sql.Literal(MARKER)))
            connection.execute(sql.SQL('REVOKE ALL ON DATABASE {} FROM PUBLIC').format(sql.Identifier(target.database)))
        connection.execute(sql.SQL('GRANT CONNECT ON DATABASE {} TO {}').format(sql.Identifier(target.database),sql.Identifier(target.username)))
        if record and record[1]==target.username:
            connection.execute(sql.SQL('ALTER DATABASE {} OWNER TO {}').format(sql.Identifier(target.database),sql.Identifier(migration.username)))
    # Upgrade only the dedicated pilot created by this tool, preserving every row.
    source=get_database_url()
    with psycopg.connect(host=target.host,port=target.port or 5432,dbname=target.database,user='n8n',password=os.environ['POSTGRES_PASSWORD']) as connection:
        for (table,) in connection.execute("SELECT tablename FROM pg_tables WHERE schemaname='public' AND tableowner=%s",(target.username,)).fetchall():
            connection.execute(sql.SQL('ALTER TABLE public.{} OWNER TO {}').format(sql.Identifier(table),sql.Identifier(migration.username)))
    verify_marker(migration)


def grant_runtime(target,migration):
    with psycopg.connect(host=migration.host,port=migration.port or 5432,dbname=migration.database,user=migration.username,password=migration.password) as connection:
        connection.execute(sql.SQL('GRANT USAGE ON SCHEMA public TO {}').format(sql.Identifier(target.username)))
        connection.execute(sql.SQL('GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO {}').format(sql.Identifier(target.username)))
        connection.execute(sql.SQL('GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA public TO {}').format(sql.Identifier(target.username)))
        connection.execute(sql.SQL('REVOKE UPDATE,DELETE,TRUNCATE ON public.desk_audit FROM {}').format(sql.Identifier(target.username)))
        connection.execute(sql.SQL('REVOKE INSERT,UPDATE,DELETE,TRUNCATE ON public.alembic_version FROM {}').format(sql.Identifier(target.username)))
        connection.execute('REVOKE CREATE ON SCHEMA public FROM PUBLIC')
        connection.execute(sql.SQL('REVOKE CREATE ON SCHEMA public FROM {}').format(sql.Identifier(target.username)))


def verify_marker(target):
    engine=create_engine(target)
    try:
        with engine.connect() as connection:
            marker=connection.scalar(text("SELECT shobj_description(oid,'pg_database') FROM pg_database WHERE datname=current_database()"))
            if marker!=MARKER:raise RuntimeError('Operational database marker is missing')
    finally:engine.dispose()


def child_environment(values):
    excluded={'POSTGRES_PASSWORD','N8N_ENCRYPTION_KEY','DEMO_AUTOMATION_TOKEN','PILOT_BOOTSTRAP_PASSWORD','MIGRATION_DATABASE_URL','PGPASSWORD'}
    result={key:value for key,value in os.environ.items() if key not in excluded}
    result.update({key:value for key,value in values.items() if key not in excluded})
    result.update(RESOLVEAI_ENV='pilot',OPENAI_EVALUATION_ENABLED='false')
    return result


def migrate(values):
    target=make_url(values['DATABASE_URL']);migration=migration_url(values,target)
    runtime=child_environment(values);runtime['DATABASE_URL']=migration.render_as_string(hide_password=False)
    result=subprocess.run([sys.executable,'-m','alembic','upgrade','head'],cwd=ROOT,env=runtime,capture_output=True)
    if result.returncode:raise RuntimeError('Migration failed; no credentials printed. Restore rehearsal and local logs required')
    grant_runtime(target,migration)


def require_stopped(values):
    import socket
    try:
        connection=socket.create_connection(('127.0.0.1',int(values.get('APP_BIND_PORT','8002'))),timeout=1)
    except OSError:return
    connection.close()
    raise RuntimeError('Stop the pilot before applying migrations')


def initialize():
    protected_environment()
    get_database_url()  # Load the existing private Compose credential, without copying business data.
    if not ENV.exists():
        source=get_database_url()
        target=source.set(username='resolveai_pilot',password=secrets.token_urlsafe(36),database='resolveai_pilot')
        values=dict(DATABASE_URL=target.render_as_string(hide_password=False),RESOLVEAI_ENV='pilot',
            APP_BASE_URL='http://resolveai.localhost:8002',APP_BIND_PORT='8002',APP_ALLOWED_NETWORKS='127.0.0.1/32,::1/128',AUTH_COOKIE_SECURE='false',AUTH_SESSION_SECRET=secrets.token_urlsafe(48),
            OPENAI_API_KEY=os.getenv('OPENAI_API_KEY',''),OPENAI_MODEL=os.getenv('OPENAI_MODEL',''),
            OPENAI_PAID_ENABLED='false',OPENAI_EVALUATION_ENABLED='false',AUTOMATION_TOKEN=secrets.token_urlsafe(48),
            OIDC_ISSUER='',OIDC_CLIENT_ID='',OIDC_CLIENT_SECRET='',PILOT_BOOTSTRAP_PASSWORD=secrets.token_urlsafe(24))
        # JSON string quoting is valid dotenv syntax and preserves literal special characters.
        ENV.write_text(''.join(key+'='+json.dumps(value)+'\n' for key,value in values.items()),encoding='utf-8')
        private(ENV)
    values,target=configuration();require_stopped(values)
    if 'MIGRATION_DATABASE_URL' not in values:
        values['MIGRATION_DATABASE_URL']=target.set(username=target.username+'_migrate',password=secrets.token_urlsafe(36)).render_as_string(hide_password=False)
        ENV.write_text(''.join(key+'='+json.dumps(value)+'\n' for key,value in values.items()),encoding='utf-8');private(ENV)
    provision(target,migration_url(values,target));migrate(values)
    RUNTIME.mkdir(parents=True,exist_ok=True);private(RUNTIME)
    from sqlalchemy.orm import Session
    from app.desk_models import AuthUser,DeskSettings
    from app.desk_schemas import SettingsInput
    from app.auth import PASSWORDS
    engine=create_engine(target)
    try:
        with Session(engine) as session:
            from sqlalchemy import select
            if session.scalar(select(AuthUser.id).limit(1)) is None:
                session.add(AuthUser(id=str(uuid4()),login='administrator',name='Administrator',role='admin',active=True,
                    revision=1,password_hash=PASSWORDS.hash(values['PILOT_BOOTSTRAP_PASSWORD']),must_change_password=True))
            if session.get(DeskSettings,1) is None:
                session.add(DeskSettings(id=1,revision=1,values=SettingsInput(live_enabled=True,automation_enabled=True,
                    automation_mock=False,portal_live_enabled=True,sla_enabled=True,daily_budget_usd=0,request_cap_usd=0,rag_mode='text').model_dump()))
            session.commit()
    finally:engine.dispose()
    print('Pilot initialized: empty operational data, separate database/login, forced administrator password change.')
    print('Read the temporary administrator password only in the ignored .env.pilot; do not copy it to chat or Git.')
    print('Paid API remains blocked. No tickets, teams or knowledge fixtures were imported.')


def dump_command(target,program,*arguments,stdin=None,output=None):
    from scripts.setup_n8n import docker_path
    if '\n' in target.password or '\r' in target.password:raise RuntimeError('Database password cannot contain a newline for this transport')
    # The password travels via stdin, never command arguments or logs.
    wrapper='IFS= read -r PGPASSWORD; export PGPASSWORD; exec "$@"'
    command=[docker_path(),'compose','exec','-T','postgres','sh','-c',wrapper,'resolveai-backup',program,
             '--host=127.0.0.1','--username='+target.username,'--dbname='+target.database,*arguments]
    process=subprocess.Popen(command,cwd=ROOT,stdin=subprocess.PIPE,stdout=output or subprocess.PIPE,stderr=subprocess.PIPE)
    if stdin is None:
        result,error=process.communicate(target.password.encode()+b'\n',timeout=120)
    else:
        process.stdin.write(target.password.encode()+b'\n')
        while block:=stdin.read(1024*1024):process.stdin.write(block)
        process.stdin.close();process.stdin=None
        result,error=process.communicate(timeout=120)
    if process.returncode:raise RuntimeError('Database backup/restore failed. No private payload or credentials printed')
    return result


def backup(values,target):
    verify_marker(target)
    folder=RUNTIME/'backups';folder.mkdir(parents=True,exist_ok=True);private(folder)
    name=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+uuid4().hex[:8]+'.dump'
    path=folder/name
    with path.open('xb') as stream:
        dump_command(target,'pg_dump','--format=custom','--no-owner','--no-acl',
                     '--exclude-table-data=auth_sessions','--exclude-table-data=auth_throttles',output=stream)
    private(path)
    with path.open('rb') as stream:checksum=file_digest(stream,'sha256').hexdigest()
    engine=create_engine(target)
    with engine.connect() as connection:revision=connection.scalar(text('SELECT version_num FROM alembic_version'))
    engine.dispose()
    metadata=dict(database=target.database,sha256=checksum,alembic_revision=revision,
                  created_at=datetime.now(timezone.utc).isoformat(),sessions_excluded=True,
                  commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT).decode().strip(),
                  working_tree_dirty=subprocess.run(['git','-c','core.safecrlf=false','diff','--quiet'],cwd=ROOT).returncode!=0)
    manifest=path.with_suffix('.json');manifest.write_text(json.dumps(metadata),encoding='utf-8');private(manifest)
    print('Backup ready: '+str(path.relative_to(ROOT)))
    return path


def restore(values,target,path,database):
    path=Path(path).resolve()
    if not path.is_relative_to((RUNTIME/'backups').resolve()) or not path.is_file():raise RuntimeError('Use a backup from the private pilot backup directory')
    metadata=json.loads(path.with_suffix('.json').read_text(encoding='utf-8'))
    with path.open('rb') as stream:checksum=file_digest(stream,'sha256').hexdigest()
    with path.open('rb') as stream:header=stream.read(5)
    if checksum!=metadata['sha256'] or header!=b'PGDMP':
        raise RuntimeError('Backup integrity validation failed')
    if not re.fullmatch(r'resolveai_pilot_restore_[a-z0-9_]{1,30}',database):raise RuntimeError('Restore is allowed only into a new resolveai_pilot_restore_<suffix> database')
    destination=target.set(database=database)
    with admin_connection() as connection:
        if connection.execute('SELECT 1 FROM pg_database WHERE datname=%s',(database,)).fetchone():raise RuntimeError('Restore target already exists; no data overwritten')
    migration=migration_url(values,destination)
    provision(destination,migration)
    with path.open('rb') as stream:
        dump_command(migration,'pg_restore','--exit-on-error','--single-transaction','--no-owner','--no-acl',stdin=stream)
    grant_runtime(destination,migration)
    print('Restore completed into a NEW rehearsal database. Existing operational database was not changed.')
    return destination


def run(values,target):
    verify_marker(target)
    from urllib.parse import urlsplit
    port=int(values.get('APP_BIND_PORT','8002'))
    if not 1024<=port<=65535 or port in {8000,8001}:raise RuntimeError('Use a separate unprivileged pilot port')
    # The application always binds loopback. A corporate reverse proxy is a separate approved deployment step.
    return subprocess.call([sys.executable,'-m','uvicorn','app.main:app','--host','127.0.0.1','--port',str(port),
                            '--proxy-headers','--forwarded-allow-ips','127.0.0.1','--no-access-log'],cwd=ROOT,env=child_environment(values))


def main():
    parser=argparse.ArgumentParser(description='ResolveAI private operational pilot lifecycle; no paid API calls.')
    parser.add_argument('command',choices=['init','run','backup','migrate','restore','check'])
    parser.add_argument('--backup');parser.add_argument('--database')
    args=parser.parse_args()
    try:
        if args.command=='init':initialize();return 0
        values,target=configuration();verify_marker(target)
        if args.command=='run':return run(values,target)
        if args.command=='backup':backup(values,target)
        if args.command=='migrate':require_stopped(values);backup(values,target);migrate(values);print('Migration completed after backup.')
        if args.command=='restore':
            if not args.backup or not args.database:raise RuntimeError('Provide --backup and a NEW --database')
            restore(values,target,args.backup,args.database)
        if args.command=='check':
            engine=create_engine(target)
            with engine.connect() as connection:
                tables=connection.scalar(text("SELECT count(*) FROM information_schema.tables WHERE table_schema='public'"))
                fake=connection.scalar(text("SELECT count(*) FROM desk_audit WHERE action='demo.seeded'"))
                if fake:raise RuntimeError('Demo data detected; pilot startup refused')
            engine.dispose()
            print('Pilot database verified; tables='+str(tables)+'. Paid API approved: '+str(values.get('OPENAI_PAID_ENABLED')=='true')+'. No network call to OpenAI.')
    except Exception as error:
        print('Pilot operation stopped safely ['+type(error).__name__+']. Check the private configuration, database availability and deployment instructions. No secrets printed.',file=sys.stderr)
        return 1
    return 0


if __name__=='__main__':raise SystemExit(main())
