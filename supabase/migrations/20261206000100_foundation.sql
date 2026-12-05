create role nr_web login noinherit nobypassrls;
create role nr_worker login noinherit nobypassrls;
create role nr_checkpoint login noinherit nobypassrls;
create schema nr;
create schema nr_checkpoints;
revoke all on schema nr,nr_checkpoints from public;
grant usage on schema nr to nr_web,nr_worker;
grant usage on schema nr_checkpoints to nr_checkpoint;

create table nr.app_users (
    id uuid primary key default gen_random_uuid(), active boolean not null default true,
    created_at timestamptz not null default now()
);
create table nr.user_identities (
    issuer text, subject text check(subject like '%|%'),
    user_id uuid not null references nr.app_users, primary key(issuer,subject)
);
create table nr.tenants (
    id uuid primary key default gen_random_uuid(), name text not null, active boolean not null default true
);
create table nr.memberships (
    tenant_id uuid references nr.tenants, user_id uuid references nr.app_users,
    role text not null check(role='member'), active boolean not null default true,
    created_at timestamptz not null default now(), primary key(tenant_id,user_id)
);
create table nr.connected_clients (
    tenant_id uuid,user_id uuid,client_id text,active boolean not null default true,
    primary key(user_id,client_id,tenant_id),
    foreign key(tenant_id,user_id) references nr.memberships
);

create function nr.resolve(i text,s text,c text) returns table(tenant_id uuid,owner_id uuid)
language sql stable security definer set search_path=pg_catalog,pg_temp as $$
    select t,u from (
        select tenants.id t, app_users.id u,count(*) over() n
        from nr.user_identities x
        join nr.app_users on app_users.id=x.user_id and app_users.active
        join nr.connected_clients cc on cc.user_id=x.user_id and cc.active and cc.client_id=c
        join nr.memberships m on (m.tenant_id,m.user_id)=(cc.tenant_id,cc.user_id) and m.active
        join nr.tenants on tenants.id=m.tenant_id and tenants.active
        where x.issuer=i and x.subject=s
    ) matches where n=1
$$;

create function nr.context() returns table(tenant_id uuid,owner_id uuid)
language sql stable as $$
    select * from nr.resolve(current_setting('nr.issuer',true),current_setting('nr.subject',true),
                             current_setting('nr.client',true))
    where tenant_id::text=current_setting('nr.tenant',true)
      and owner_id::text=current_setting('nr.owner',true)
$$;
create table nr.upload_intents (
    id uuid primary key, tenant_id uuid not null, owner_id uuid not null,
    foreign key (tenant_id,owner_id) references nr.memberships,
    issuer text not null,subject text not null,client_id text not null,
    token_hash bytea not null check(octet_length(token_hash)=32), expires_at timestamptz not null,
    state text not null default 'pending' check(state in ('pending','consumed','completed','failed','purging')),
    object_key uuid unique not null, declared_size bigint, idempotency_key uuid,
    writing boolean not null default false,
    created_at timestamptz not null default now(), consumed_at timestamptz,
    unique(tenant_id,owner_id,client_id,idempotency_key),unique(tenant_id,owner_id,id,object_key)
);
create table nr.documents (
    id uuid primary key, tenant_id uuid not null, owner_id uuid not null,
    foreign key (tenant_id,owner_id) references nr.memberships,
    upload_id uuid unique not null, version uuid unique not null,
    foreign key(tenant_id,owner_id,upload_id,version)
        references nr.upload_intents(tenant_id,owner_id,id,object_key),
    digest bytea not null check(octet_length(digest)=32),
    size bigint not null check(size between 1 and 10485760),
    content_type text not null default 'application/pdf' check(content_type='application/pdf'),
    status text not null default 'QUEUED', parsed jsonb,page_count int,character_count int,error_code text,
    created_at timestamptz not null default now(),retain_until timestamptz not null,
    unique(tenant_id,owner_id,id,version), unique(tenant_id,owner_id,id)
);
create table nr.jobs (
    id uuid primary key default gen_random_uuid(), tenant_id uuid not null, owner_id uuid not null,
    foreign key (tenant_id,owner_id) references nr.memberships,
    kind text not null default 'parse' check(kind='parse'), resource_id uuid unique not null,
    foreign key(tenant_id,owner_id,resource_id) references nr.documents(tenant_id,owner_id,id) on delete cascade,
    status text not null default 'pending', attempts int not null default 0,
    max_attempts int not null check(max_attempts between 1 and 10),
    available_at timestamptz not null default now(), lease_until timestamptz,lease_token uuid,
    worker_id text,error_code text,created_at timestamptz not null default now()
);
create index on nr.jobs(available_at) where status='pending';
create index on nr.jobs(lease_until) where status='running';
create index on nr.jobs(tenant_id,owner_id);
create index on nr.documents(retain_until);
create index on nr.upload_intents(expires_at) where state<>'completed';
create table nr.workflows (
    id uuid primary key, tenant_id uuid not null, owner_id uuid not null,
    foreign key (tenant_id,owner_id) references nr.memberships,
    document_id uuid not null,version uuid not null,
    foreign key(tenant_id,owner_id,document_id,version)
        references nr.documents(tenant_id,owner_id,id,version) on delete cascade,
    unique(tenant_id,owner_id,version), unique(tenant_id,owner_id,id),
    status text not null, stage text not null,execution jsonb,decision jsonb,
    created_at timestamptz not null default now(),updated_at timestamptz not null default now()
);
create table nr.workflow_attempts (
    id uuid primary key default gen_random_uuid(), tenant_id uuid not null, owner_id uuid not null,
    foreign key (tenant_id,owner_id) references nr.memberships,
    workflow_id uuid not null unique,
    foreign key(tenant_id,owner_id,workflow_id) references nr.workflows(tenant_id,owner_id,id) on delete cascade,
    state text not null,started_at timestamptz not null default now(),completed_at timestamptz,
    provider text,model text,usage jsonb,cost numeric,latency_ms bigint
);
create table nr.audit_events (
    id uuid primary key default gen_random_uuid(), tenant_id uuid not null, owner_id uuid not null,
    foreign key (tenant_id,owner_id) references nr.memberships,
    client_id text not null, action text not null, resource_type text not null,
    resource_id uuid not null, metadata jsonb not null default '{}' check(metadata='{}'),
    created_at timestamptz not null default now()
);
create index on nr.audit_events(tenant_id,owner_id);

do $$
declare tbl text; predicate text;
begin
    foreach tbl in array array['app_users','user_identities','tenants','memberships','connected_clients',
        'upload_intents','documents','jobs','workflows','workflow_attempts','audit_events'] loop
        execute format('alter table nr.%I enable row level security',tbl);
        execute format('alter table nr.%I force row level security',tbl);
    end loop;
    foreach tbl in array array['upload_intents','documents','jobs','workflows','workflow_attempts','audit_events'] loop
        predicate := '(tenant_id,owner_id) in (select * from nr.context())';
        if tbl='upload_intents' then
            predicate := predicate || ' and issuer=current_setting(''nr.issuer'',true)
                and subject=current_setting(''nr.subject'',true) and client_id=current_setting(''nr.client'',true)';
        elsif tbl='documents' then
            predicate := predicate || ' and retain_until>now()';
        elsif tbl='workflows' then
            predicate := predicate || ' and document_id in (select id from nr.documents)';
        elsif tbl='workflow_attempts' then
            predicate := predicate || ' and workflow_id in (select id from nr.workflows)';
        end if;
        execute format('create policy reading on nr.%I for select to nr_web using (%s)',tbl,predicate);
        execute format('create policy creating on nr.%I for insert to nr_web with check (%s)',tbl,predicate);
        execute format('create policy changing on nr.%I for update to nr_web using (%s) with check (%s)',tbl,predicate,predicate);
        execute format('create policy removing on nr.%I for delete to nr_web using (false)',tbl);
    end loop;
end $$;

revoke all on all functions in schema nr from public;
grant execute on function nr.resolve(text,text,text),nr.context() to nr_web;
grant select,insert on nr.upload_intents,nr.documents,nr.workflows,nr.workflow_attempts,nr.jobs,nr.audit_events to nr_web;
grant update(state,consumed_at,writing) on nr.upload_intents to nr_web;
grant update(status,stage,execution,decision,updated_at) on nr.workflows to nr_web;
grant update(state,completed_at,provider,model,usage,cost,latency_ms) on nr.workflow_attempts to nr_web;
