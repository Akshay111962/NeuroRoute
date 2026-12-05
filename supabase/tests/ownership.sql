begin;
create extension if not exists pgtap with schema extensions;
grant usage on schema extensions to nr_web;
set local search_path=extensions,public,pg_catalog;
select plan(7);
select ok(not (select rolbypassrls or rolsuper from pg_roles where rolname='nr_web'),'restricted runtime');
select is((select count(*)::int from pg_class where relnamespace='nr'::regnamespace and relkind='r'
    and relrowsecurity and relforcerowsecurity),11,'forced policies');
insert into nr.tenants(id,name) values(md5('tenant1')::uuid,'synthetic');
insert into nr.app_users(id) values(md5('user1')::uuid);
insert into nr.user_identities values('issuer','auth0|1',md5('user1')::uuid);
insert into nr.memberships values(md5('tenant1')::uuid,md5('user1')::uuid,'member');
insert into nr.connected_clients values(md5('tenant1')::uuid,md5('user1')::uuid,'client');
insert into nr.audit_events(tenant_id,owner_id,client_id,action,resource_type,resource_id)
    values(md5('tenant1')::uuid,md5('user1')::uuid,'client','test1','document',gen_random_uuid());
insert into nr.tenants(id,name) values(md5('tenant2')::uuid,'synthetic');
insert into nr.app_users(id) values(md5('user2')::uuid);
insert into nr.user_identities values('issuer','auth0|2',md5('user2')::uuid);
insert into nr.memberships values(md5('tenant2')::uuid,md5('user2')::uuid,'member');
insert into nr.connected_clients values(md5('tenant2')::uuid,md5('user2')::uuid,'client');
insert into nr.audit_events(tenant_id,owner_id,client_id,action,resource_type,resource_id)
    values(md5('tenant2')::uuid,md5('user2')::uuid,'client','test2','document',gen_random_uuid());
set local role nr_web;
select is((select count(*)::int from nr.audit_events),0,'default deny');
do $$ begin
    perform set_config('nr.issuer','issuer',true),set_config('nr.subject','auth0|1',true),
        set_config('nr.client','client',true),set_config('nr.owner',md5('user1')::uuid::text,true),
        set_config('nr.tenant',md5('tenant1')::uuid::text,true);
end $$;
select results_eq('select action from nr.audit_events',array['test1'],'only own tenant');
select throws_ok('delete from nr.audit_events','42501',null,'append only');
set local nr.client='unlinked';
select is((select count(*)::int from nr.audit_events),0,'unlinked client');
reset role;
select is((select count(*)::int from nr.audit_events where action in ('test1','test2')),2,'no mutation');
select * from finish();
rollback;
