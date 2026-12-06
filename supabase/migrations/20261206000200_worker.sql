-- Worker has no direct table privileges. Only these constrained operations.
create function nr.claim(worker text, seconds int)
returns table(job uuid, token uuid, document uuid, version uuid, size bigint, digest bytea, exhausted boolean)
language sql security definer set search_path=pg_catalog,pg_temp as $$
    with candidate as (
        select j.id,d.version,d.size,d.digest,j.attempts>=j.max_attempts exhausted
        from nr.jobs j join nr.documents d on d.id=j.resource_id
        join nr.upload_intents i on i.id=d.upload_id
        where ((j.status='pending' and j.available_at<=now()) or
               (j.status='running' and j.lease_until<=now())) and d.retain_until>now()
          and (j.tenant_id,j.owner_id) in (select * from nr.resolve(i.issuer,i.subject,i.client_id))
        order by j.available_at limit 1 for update of j skip locked
    )
    update nr.jobs j set status='running',worker_id=worker,lease_token=gen_random_uuid(),
        attempts=least(j.max_attempts+1,j.attempts+1),
        lease_until=clock_timestamp()+least(seconds,600)*interval '1 second'
    from candidate c where j.id=c.id
    returning j.id,j.lease_token,j.resource_id,c.version,c.size,c.digest,c.exhausted
$$;

create function nr.advance(job uuid,token uuid,worker text,seconds int,outcome text,payload jsonb,
    expected_document uuid,expected_version uuid,expected_size bigint,expected_digest bytea)
returns boolean language plpgsql security definer set search_path=pg_catalog,pg_temp as $$
declare j nr.jobs; i nr.upload_intents; next_status text;
begin
    select * into j from nr.jobs where id=job and lease_token=token and worker_id=worker
        and status='running' for update;
    if not found or j.lease_until<=clock_timestamp() then return false; end if;
    select u.* into i from nr.documents d join nr.upload_intents u on u.id=d.upload_id
        where d.id=j.resource_id and d.retain_until>clock_timestamp()
        and (d.id,d.version,d.size,d.digest)=(expected_document,expected_version,expected_size,expected_digest)
        and (d.tenant_id,d.owner_id) in (select * from nr.resolve(u.issuer,u.subject,u.client_id));
    if not found then return false; end if;
    if outcome='heartbeat' then
        update nr.jobs set lease_until=clock_timestamp()+least(seconds,600)*interval '1 second' where id=job;
        return true;
    end if;
    if outcome='READY' and j.attempts<=j.max_attempts and payload->>'document_id'=j.resource_id::text then
        next_status := 'completed';
        update nr.documents set status='READY',parsed=payload,page_count=(payload->>'page_count')::int,
            character_count=(payload->>'character_count')::int where id=j.resource_id;
    elsif outcome='RETRY' and j.attempts<j.max_attempts then
        next_status := 'pending';
    elsif outcome in ('RETRY','INVALID_PDF','INTEGRITY','EXHAUSTED','PROCESSING_FAILED') then
        next_status := 'dead';
        update nr.documents set status='FAILED',error_code=case when outcome='RETRY' then 'EXHAUSTED'
            else outcome end where id=j.resource_id;
    else return false;
    end if;
    update nr.jobs set status=next_status,lease_token=null,lease_until=null,
        available_at=now()+attempts*interval '5 seconds',error_code=nullif(outcome,'READY') where id=job;
    insert into nr.audit_events(tenant_id,owner_id,client_id,action,resource_type,resource_id)
        values(j.tenant_id,j.owner_id,i.client_id,outcome,'document',j.resource_id);
    return true;
end $$;

create function nr.purge_candidate() returns table(intent uuid,key uuid,workflow uuid,has_object boolean)
language sql security definer set search_path=pg_catalog,pg_temp as $$
    with candidate as (
        select i.id,w.id flow from nr.upload_intents i
        left join nr.documents d on d.upload_id=i.id
        left join nr.workflows w on w.document_id=d.id
        where (i.state='pending' and i.expires_at<=now())
           or (i.state in ('failed','consumed') and i.consumed_at<now()-interval '10 minutes')
           or (i.state='completed' and d.retain_until<now()-interval '10 minutes')
           or i.state='purging'
        order by i.expires_at limit 1 for update of i skip locked
    )
    update nr.upload_intents i set state='purging' from candidate c where i.id=c.id
    returning i.id,i.object_key,c.flow,i.writing
$$;

create function nr.purged(intent uuid,key uuid) returns void
language plpgsql security definer set search_path=pg_catalog,pg_temp as $$
begin
    perform 1 from nr.upload_intents where id=intent and object_key=key and state='purging' for update;
    if found then
        delete from nr.documents where upload_id=intent and version=key and retain_until<now();
        delete from nr.upload_intents where id=intent;
    end if;
end $$;
revoke all on all functions in schema nr from public;
grant execute on function nr.claim(text,int),nr.advance(uuid,uuid,text,int,text,jsonb,uuid,uuid,bigint,bytea),
    nr.purge_candidate(),nr.purged(uuid,uuid) to nr_worker;
