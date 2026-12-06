begin;
create extension if not exists pgtap with schema extensions;
grant usage on schema extensions to nr_web;
-- Supabase's migration administrator can administer the role, but PostgreSQL
-- 17 requires a separate SET option. This grant rolls back with the fixtures.
grant nr_web to current_user with set true;
set local search_path = extensions, public, pg_catalog;

select plan(66);

select is(current_setting('server_version_num')::int / 10000, 17, 'PostgreSQL major version');
select results_eq(
    $$select version::text from supabase_migrations.schema_migrations order by version$$,
    array['20261206000100','20261206000200'], 'both NR-018 migrations applied');
select is((select count(*)::int from pg_class where relnamespace='nr'::regnamespace and relkind='r'
    and relrowsecurity),11,'RLS is enabled on all 11 tables');
select is((select count(*)::int from pg_class where relnamespace='nr'::regnamespace and relkind='r'
    and relforcerowsecurity),11,'RLS is forced on all 11 tables');
select is((select count(*)::int from pg_roles where rolname in ('nr_web','nr_worker','nr_checkpoint')
    and not (rolsuper or rolbypassrls or rolinherit)),3,'all three runtime roles are restricted');
select is((select count(*)::int from pg_class where relnamespace='nr'::regnamespace and relkind='r'
    and relowner in ('nr_web'::regrole,'nr_worker'::regrole,'nr_checkpoint'::regrole)),
    0,'runtime roles do not own tables');
select ok(not has_schema_privilege(role_name,'nr','USAGE')
    and not has_schema_privilege(role_name,'nr_checkpoints','USAGE'),
    role_name || ' cannot use private schemas')
from unnest(array['anon','authenticated','service_role']) as role_name;
select ok(not has_schema_privilege('nr_web','nr_checkpoints','USAGE'),'web cannot access checkpoints');
select ok(not has_table_privilege('nr_web','nr.' || relation,'SELECT'),'web cannot read ' || relation)
from unnest(array['app_users','user_identities','tenants','memberships','connected_clients']) as relation;
select ok(has_function_privilege('nr_worker','nr.claim(text,integer)','EXECUTE') and
    not has_function_privilege('nr_web','nr.claim(text,integer)','EXECUTE') and
    not has_table_privilege('nr_worker','nr.jobs','SELECT'),'worker claims through its restricted function');
select ok((select relrowsecurity from pg_class where oid='storage.objects'::regclass)
    and not exists(select from pg_policies where schemaname='storage' and tablename='objects'),
    'Storage objects enforce RLS with no direct client policies');

do $$
declare
    fixture integer;
    tenant uuid;
    account uuid;
    intent uuid;
    document uuid;
    version uuid;
    workflow uuid;
begin
    for fixture in 1..2 loop
        tenant := md5('tenant' || fixture)::uuid;
        account := md5('user' || fixture)::uuid;
        intent := md5('intent' || fixture)::uuid;
        document := md5('document' || fixture)::uuid;
        version := md5('version' || fixture)::uuid;
        workflow := md5('workflow' || fixture)::uuid;
        insert into nr.tenants(id,name) values (tenant,'synthetic');
        insert into nr.app_users(id) values (account);
        insert into nr.user_identities values ('issuer','auth0|' || fixture,account);
        insert into nr.memberships(tenant_id,user_id,role) values (tenant,account,'member');
        insert into nr.connected_clients(tenant_id,user_id,client_id) values (tenant,account,'client');
        insert into nr.upload_intents(id,tenant_id,owner_id,issuer,subject,client_id,token_hash,
            expires_at,object_key,state)
            values (intent,tenant,account,'issuer','auth0|' || fixture,'client',
                decode(repeat('01',32),'hex'),now()+interval '1 hour',version,'completed');
        insert into nr.documents(id,tenant_id,owner_id,upload_id,version,digest,size,retain_until)
            values (document,tenant,account,intent,version,decode(repeat('02',32),'hex'),100,
                now()+interval '1 day');
        insert into nr.jobs(tenant_id,owner_id,resource_id,max_attempts) values (tenant,account,document,3);
        insert into nr.workflows(id,tenant_id,owner_id,document_id,version,status,stage)
            values (workflow,tenant,account,document,version,'WAITING_FOR_REVIEW','review');
        insert into nr.workflow_attempts(tenant_id,owner_id,workflow_id,state)
            values (tenant,account,workflow,'completed');
        insert into nr.audit_events(tenant_id,owner_id,client_id,action,resource_type,resource_id)
            values (tenant,account,'client','test','document',document);
    end loop;
end $$;

set local role nr_web;
select is_empty(format('select id from nr.%I', relation), 'missing context · ' || relation)
from unnest(array['upload_intents', 'documents', 'jobs', 'workflows', 'workflow_attempts', 'audit_events']) as relation;

do $$ begin
    perform set_config('nr.issuer','issuer',true),
        set_config('nr.subject','auth0|1',true),
        set_config('nr.client','client',true),
        set_config('nr.owner',md5('user1')::uuid::text,true),
        set_config('nr.tenant',md5('tenant1')::uuid::text,true);
end $$;
select results_eq(format('select owner_id from nr.%I', relation),
    $$values (md5('user1')::uuid)$$, 'user 1 sees only their row · ' || relation)
from unnest(array['upload_intents', 'documents', 'jobs', 'workflows', 'workflow_attempts', 'audit_events']) as relation;
select throws_ok(
    $$insert into nr.audit_events(tenant_id,owner_id,client_id,action,resource_type,resource_id)
      values (md5('tenant2')::uuid,md5('user2')::uuid,'client','forbidden','document',gen_random_uuid())$$,
    '42501', null, 'cross-tenant insert fails');
select is_empty($$update nr.upload_intents set state='failed' where id=md5('intent2')::uuid returning id$$,
    'cannot change another owner’s upload intent');
select is_empty($$update nr.workflows set status='FAILED' where id=md5('workflow2')::uuid returning id$$,
    'cannot change another tenant’s workflow');
select throws_ok('delete from nr.audit_events','42501',null,'audit events are append-only');

set local nr.client = 'unlinked';
select is_empty(format('select id from nr.%I', relation), 'unlinked client · ' || relation)
from unnest(array['upload_intents', 'documents', 'jobs', 'workflows', 'workflow_attempts', 'audit_events']) as relation;
reset role;
update nr.memberships set active=false where user_id=md5('user1')::uuid;
set local role nr_web;
set local nr.client = 'client';
select is_empty(format('select id from nr.%I', relation), 'inactive membership · ' || relation)
from unnest(array['upload_intents', 'documents', 'jobs', 'workflows', 'workflow_attempts', 'audit_events']) as relation;
reset role;
update nr.memberships set active=true where user_id=md5('user1')::uuid;
insert into nr.memberships(tenant_id,user_id,role) values (md5('tenant2')::uuid,md5('user1')::uuid,'member');
insert into nr.connected_clients(tenant_id,user_id,client_id)
    values (md5('tenant2')::uuid,md5('user1')::uuid,'client');
set local role nr_web;
select is_empty(format('select id from nr.%I', relation), 'ambiguous tenant · ' || relation)
from unnest(array['upload_intents', 'documents', 'jobs', 'workflows', 'workflow_attempts', 'audit_events']) as relation;
reset role;

select is((select state from nr.upload_intents where id=md5('intent2')::uuid),'completed',
    'other upload intent was unchanged');
select is((select status from nr.workflows where id=md5('workflow2')::uuid),'WAITING_FOR_REVIEW',
    'other workflow was unchanged');
select results_eq('select action from nr.audit_events order by action',array['test','test'],
    'no unauthorized audit insert or delete');

set local role nr_web;
set local nr.issuer = '';
set local nr.subject = '';
set local nr.client = '';
set local nr.owner = '';
set local nr.tenant = '';
savepoint request_context;
do $$ begin
    perform set_config('nr.issuer','issuer',true),
        set_config('nr.subject','auth0|2',true),
        set_config('nr.client','client',true),
        set_config('nr.owner',md5('user2')::uuid::text,true),
        set_config('nr.tenant',md5('tenant2')::uuid::text,true);
end $$;
-- Setting changes roll back on the same connection. Assertion state is kept outside the savepoint.
rollback to savepoint request_context;
select is_empty(format('select id from nr.%I', relation), 'transaction-local context rolled back · ' || relation)
from unnest(array['upload_intents', 'documents', 'jobs', 'workflows', 'workflow_attempts', 'audit_events']) as relation;
do $$ begin
    perform set_config('nr.issuer','issuer',true),
        set_config('nr.subject','auth0|2',true),
        set_config('nr.client','client',true),
        set_config('nr.owner',md5('user2')::uuid::text,true),
        set_config('nr.tenant',md5('tenant2')::uuid::text,true);
end $$;
select results_eq(format('select owner_id from nr.%I', relation),
    $$values (md5('user2')::uuid)$$, 'user 2 sees only their row · ' || relation)
from unnest(array['upload_intents', 'documents', 'jobs', 'workflows', 'workflow_attempts', 'audit_events']) as relation;

select * from finish();
rollback;
