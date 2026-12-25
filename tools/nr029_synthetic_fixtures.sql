-- Run with psql -X. Use this only against a disposable or explicitly approved database.
-- Default: seed and roll back. Set nr029_apply=true to persist the selected operation.
-- Set nr029_cleanup=true to remove the reserved fixture rows after verification.
\set ON_ERROR_STOP on
\if :{?nr029_apply}
\else
    \set nr029_apply false
\endif
\if :{?nr029_cleanup}
\else
    \set nr029_cleanup false
\endif

begin;
set local lock_timeout = '3s';
set local statement_timeout = '15s';

create temporary table nr029_fixture on commit drop as
select label,
       ('02900000-5f6e-4b98-8001-' || lpad(tenant::text, 12, '0'))::uuid as tenant_id,
       ('02900000-5f6e-4b98-8002-' || suffix)::uuid as owner_id,
       ('02900000-5f6e-4b98-8003-' || suffix)::uuid as upload_id,
       ('02900000-5f6e-4b98-8004-' || suffix)::uuid as document_id,
       ('02900000-5f6e-4b98-8005-' || suffix)::uuid as version,
       ('02900000-5f6e-4b98-8006-' || suffix)::uuid as workflow_id,
       'NR-029 synthetic tenant ' || tenant as tenant_name,
       'NR029-SYNTHETIC-INVOICE-' || label as canary
from (values ('A', 1, 1), ('B', 1, 2), ('C', 2, 3)) as users(label, tenant, owner_slot)
cross join lateral (select lpad(owner_slot::text, 12, '0') as suffix) as ids;

\if :nr029_cleanup
    do $cleanup$
    begin
        if (select count(*) from nr.tenants t
            join (select distinct tenant_id, tenant_name from nr029_fixture) f
              on t.id = f.tenant_id and t.name = f.tenant_name) <> 2
           or (select count(*) from nr.workflows w join nr029_fixture f
                on (w.id, w.tenant_id, w.owner_id, w.document_id, w.version) =
                   (f.workflow_id, f.tenant_id, f.owner_id, f.document_id, f.version)
               where w.execution #>> '{result,invoice,fields,invoice_number,value}' = f.canary) <> 3
           or exists (select 1 from nr.jobs j join nr029_fixture f on j.resource_id = f.document_id)
           or exists (select 1 from nr.workflow_attempts a join nr029_fixture f on a.workflow_id = f.workflow_id)
           or (select count(*) from nr.connected_clients c join nr029_fixture f
                on c.user_id = f.owner_id and c.tenant_id = f.tenant_id) <> 3
           or (select count(*) from nr.user_identities i join nr029_fixture f on i.user_id = f.owner_id) <> 3
        then
            raise exception 'NR-029 fixture identity or dependency check failed';
        end if;
    end
    $cleanup$;

    delete from nr.workflows w using nr029_fixture f
    where (w.id, w.tenant_id, w.owner_id) = (f.workflow_id, f.tenant_id, f.owner_id);
    delete from nr.documents d using nr029_fixture f
    where (d.id, d.tenant_id, d.owner_id, d.upload_id, d.version) =
          (f.document_id, f.tenant_id, f.owner_id, f.upload_id, f.version);
    delete from nr.upload_intents u using nr029_fixture f
    where (u.id, u.tenant_id, u.owner_id, u.object_key) =
          (f.upload_id, f.tenant_id, f.owner_id, f.version);
    delete from nr.connected_clients c using nr029_fixture f
    where (c.user_id, c.tenant_id) = (f.owner_id, f.tenant_id);
    delete from nr.memberships m using nr029_fixture f
    where (m.user_id, m.tenant_id) = (f.owner_id, f.tenant_id);
    delete from nr.user_identities i using nr029_fixture f where i.user_id = f.owner_id;
    delete from nr.app_users u using nr029_fixture f where u.id = f.owner_id;
    delete from nr.tenants t using nr029_fixture f
    where (t.id, t.name) = (f.tenant_id, f.tenant_name);
\else
    \if :{?nr029_issuer}
    \else
        \prompt 'Auth0 issuer from the approved synthetic sessions: ' nr029_issuer
    \endif
    \if :{?nr029_client}
    \else
        \prompt 'Approved OAuth client ID: ' nr029_client
    \endif
    \if :{?nr029_subject_a}
    \else
        \prompt 'Synthetic Auth0 subject A: ' nr029_subject_a
    \endif
    \if :{?nr029_subject_b}
    \else
        \prompt 'Synthetic Auth0 subject B: ' nr029_subject_b
    \endif
    \if :{?nr029_subject_c}
    \else
        \prompt 'Synthetic Auth0 subject C: ' nr029_subject_c
    \endif

    create temporary table nr029_identity (
        label text primary key,
        issuer text not null check (issuer like 'https://%'),
        subject text unique not null check (subject ~ '^[A-Za-z0-9_-]+\|[!-~]+$'),
        client_id text not null check (length(client_id) > 0)
    ) on commit drop;
    insert into nr029_identity values
        ('A', :'nr029_issuer', :'nr029_subject_a', :'nr029_client'),
        ('B', :'nr029_issuer', :'nr029_subject_b', :'nr029_client'),
        ('C', :'nr029_issuer', :'nr029_subject_c', :'nr029_client');

    insert into nr.tenants (id, name) select distinct tenant_id, tenant_name from nr029_fixture;
    insert into nr.app_users (id) select owner_id from nr029_fixture;
    insert into nr.user_identities (issuer, subject, user_id)
    select i.issuer, i.subject, f.owner_id from nr029_fixture f join nr029_identity i using (label);
    insert into nr.memberships (tenant_id, user_id, role)
    select tenant_id, owner_id, 'member' from nr029_fixture;
    insert into nr.connected_clients (tenant_id, user_id, client_id)
    select f.tenant_id, f.owner_id, i.client_id from nr029_fixture f join nr029_identity i using (label);
    insert into nr.upload_intents
        (id, tenant_id, owner_id, issuer, subject, client_id, token_hash, expires_at, state, object_key)
    select f.upload_id, f.tenant_id, f.owner_id, i.issuer, i.subject, i.client_id,
           decode(repeat('00', 32), 'hex'), now(), 'completed', f.version
    from nr029_fixture f join nr029_identity i using (label);
    insert into nr.documents (id, tenant_id, owner_id, upload_id, version, digest, size, retain_until)
    select document_id, tenant_id, owner_id, upload_id, version,
           decode(repeat('00', 32), 'hex'), 1, now() + interval '1 day' from nr029_fixture;
    insert into nr.workflows (id, tenant_id, owner_id, document_id, version, status, stage, execution)
    select workflow_id, tenant_id, owner_id, document_id, version, 'COMPLETED', 'finished',
           jsonb_build_object('result', jsonb_build_object(
               'validation', jsonb_build_object('overall_status', 'VERIFIED'),
               'invoice', jsonb_build_object('fields', jsonb_build_object(
                   'invoice_number', jsonb_build_object('value', canary)))))
    from nr029_fixture;
    select label, tenant_name, workflow_id from nr029_fixture order by label;
\endif

\if :nr029_apply
    commit;
\else
    rollback;
\endif
