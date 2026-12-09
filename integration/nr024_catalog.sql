-- Read-only inventory for migration review. Run with the approved project connection.
-- Contains no application rows, object keys, credentials or connection strings.
with app_schemas as (
    select oid, nspname, nspowner, nspacl
    from pg_namespace
    where nspname in ('nr', 'nr_checkpoints')
),
app_roles as (
    select rolname, rolcanlogin, rolinherit, rolsuper, rolbypassrls, rolcreaterole,
           rolcreatedb, rolreplication,
           exists(select from pg_auth_members where member = r.oid) as has_role_membership,
           exists(select from pg_class where relowner = r.oid) as owns_relation
    from pg_roles r
    where rolname in (current_user, 'nr_web', 'nr_worker', 'nr_checkpoint')
),
app_tables as (
    select n.nspname as schema_name, c.relname as table_name,
           pg_get_userbyid(c.relowner) as owner, c.relrowsecurity as rls_enabled,
           c.relforcerowsecurity as rls_forced, c.relacl as table_grants
    from pg_class c
    join app_schemas n on n.oid = c.relnamespace
    where c.relkind = 'r'
),
app_functions as (
    select p.proname as name, pg_get_function_identity_arguments(p.oid) as arguments,
           r.rolname as owner, p.prosecdef as security_definer,
           r.rolsuper or r.rolbypassrls as owner_bypasses_rls,
           p.proconfig as settings, p.proacl as execute_grants
    from pg_proc p
    join app_schemas n on n.oid = p.pronamespace and n.nspname = 'nr'
    join pg_roles r on r.oid = p.proowner
),
app_policies as (
    select schemaname, tablename, policyname, permissive, roles, cmd, qual, with_check
    from pg_policies
    where schemaname = 'nr'
       or (schemaname = 'storage' and tablename in ('buckets', 'objects'))
)
select jsonb_build_object(
    'server_version', current_setting('server_version'),
    'current_role', current_user,
    'tls', (select ssl from pg_stat_ssl where pid = pg_backend_pid()),
    'search_path', current_setting('search_path'),
    'statement_timeout', current_setting('statement_timeout'),
    'lock_timeout', current_setting('lock_timeout'),
    'migration_history_exists', to_regclass('supabase_migrations.schema_migrations') is not null,
    'schemas', (select coalesce(jsonb_agg(jsonb_build_object(
        'name', nspname, 'owner', pg_get_userbyid(nspowner), 'grants', nspacl)
        order by nspname), '[]') from app_schemas),
    'roles', (select coalesce(jsonb_agg(to_jsonb(r) order by rolname), '[]') from app_roles r),
    'tables', (select coalesce(jsonb_agg(to_jsonb(t) order by schema_name, table_name), '[]') from app_tables t),
    'functions', (select coalesce(jsonb_agg(to_jsonb(f) order by name, arguments), '[]') from app_functions f),
    'policies', (select coalesce(jsonb_agg(to_jsonb(p) order by schemaname, tablename, policyname), '[]') from app_policies p)
) as nr024_inventory;
