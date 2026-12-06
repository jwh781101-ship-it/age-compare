-- 2026-12-06 · 나이스타 내 설정 코드 백업·복원 (age_compare_backups)
-- Supabase 프로젝트 oaunkxraooxlrpqupbdr 에 적용.
--
-- 설계
--   · 코드는 서버에서 소문자·공백 제거로 정규화한 뒤 sha256 해시로만 저장한다(원문 코드는 DB에 남지 않음).
--   · 테이블은 RLS 켜고 정책 없음 + anon/authenticated 권한 회수 → REST 로 직접 읽기·쓰기 불가.
--   · 공개되는 것은 security definer RPC 두 개뿐이고, payload 는 허용 키만 골라 다시 만든다(연도 범위, 목록 50개·40자 제한).
--   · 저장 시 이미 다른 client_id 가 쓰는 코드면 'taken' 을 돌려줘 남의 설정을 덮어쓰지 못하게 한다.

begin;

create table if not exists public.age_compare_backups (
  code_hash  text primary key,
  payload    jsonb not null,
  client_id  text not null default '',
  updated_at timestamptz not null default now()
);

alter table public.age_compare_backups enable row level security;
revoke all on public.age_compare_backups from anon, authenticated;

-- 코드 정규화: 소문자 + 공백 제거
create or replace function public.age_compare_backup_norm(p_code text)
returns text
language sql
immutable
set search_path = ''
as $$
  select lower(regexp_replace(coalesce(p_code, ''), '[[:space:]]+', '', 'g'))
$$;

-- id 목록 정리: 문자열만, 1~40자, 최대 50개
create or replace function public.age_compare_backup_ids(p jsonb)
returns jsonb
language sql
immutable
set search_path = ''
as $$
  select coalesce(jsonb_agg(x), '[]'::jsonb)
  from (
    select value as x
    from jsonb_array_elements_text(case when jsonb_typeof(p) = 'array' then p else '[]'::jsonb end)
    where char_length(value) between 1 and 40
    limit 50
  ) t
$$;

create or replace function public.age_compare_backup_save(p_code text, p_data jsonb, p_client text)
returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_code    text  := public.age_compare_backup_norm(p_code);
  v_hash    text;
  v_payload jsonb;
  v_client  text  := left(coalesce(p_client, ''), 64);
  v_done    int;
begin
  if char_length(v_code) < 4 or char_length(v_code) > 20 then
    return jsonb_build_object('ok', false, 'reason', 'code_invalid');
  end if;
  if p_data is null or jsonb_typeof(p_data) <> 'object' then
    return jsonb_build_object('ok', false, 'reason', 'data_invalid');
  end if;

  v_payload := jsonb_build_object(
    'year', case
              when coalesce(p_data ->> 'year', '') ~ '^[0-9]{4}$'
               and (p_data ->> 'year')::int between 1900 and 2100
              then (p_data ->> 'year')::int else 0 end,
    'love', public.age_compare_backup_ids(p_data -> 'love'),
    'star', public.age_compare_backup_ids(p_data -> 'star'),
    'team', case
              when coalesce(p_data ->> 'team', '') ~ '^[A-Za-z0-9]{1,10}$'
              then p_data ->> 'team' else '' end,
    'tray', public.age_compare_backup_ids(p_data -> 'tray')
  );

  v_hash := encode(extensions.digest(v_code, 'sha256'), 'hex');

  -- 한 번에 처리: 이미 다른 client_id 가 잡아 둔 코드면 업데이트가 일어나지 않는다(taken).
  insert into public.age_compare_backups (code_hash, payload, client_id, updated_at)
  values (v_hash, v_payload, v_client, now())
  on conflict (code_hash) do update
    set payload    = excluded.payload,
        client_id  = excluded.client_id,
        updated_at = now()
    where public.age_compare_backups.client_id in ('', excluded.client_id)
  returning 1 into v_done;

  if v_done is null then
    return jsonb_build_object('ok', false, 'reason', 'taken');
  end if;

  return jsonb_build_object('ok', true, 'saved_at', now());
end;
$$;

create or replace function public.age_compare_backup_load(p_code text, p_client text default null)
returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_code text := public.age_compare_backup_norm(p_code);
  v_row  public.age_compare_backups;
begin
  if char_length(v_code) < 4 or char_length(v_code) > 20 then
    return jsonb_build_object('ok', false, 'reason', 'code_invalid');
  end if;

  select * into v_row
    from public.age_compare_backups
   where code_hash = encode(extensions.digest(v_code, 'sha256'), 'hex');

  if not found then
    return jsonb_build_object('ok', false, 'reason', 'not_found');
  end if;

  return jsonb_build_object('ok', true, 'data', v_row.payload, 'saved_at', v_row.updated_at);
end;
$$;

revoke all on function public.age_compare_backup_norm(text)  from public, anon, authenticated;
revoke all on function public.age_compare_backup_ids(jsonb)  from public, anon, authenticated;
revoke all on function public.age_compare_backup_save(text, jsonb, text) from public, anon, authenticated;
revoke all on function public.age_compare_backup_load(text, text) from public, anon, authenticated;
grant execute on function public.age_compare_backup_save(text, jsonb, text) to anon, authenticated;
grant execute on function public.age_compare_backup_load(text, text) to anon, authenticated;

commit;

notify pgrst, 'reload schema';
