-- 스타 나이 비교 (naistar.kr) · 공용 인물 추가
-- Supabase 프로젝트 oaunkxraooxlrpqupbdr 에 적용.
-- 로그인 없이 누구나 인물을 추가하고, 모든 사용자에게 보인다.
-- 쓰기는 security definer RPC로만. 원본 테이블은 anon 접근 차단.

create table if not exists public.age_compare_custom_people (
  id bigint generated always as identity primary key,
  person_id text not null unique,
  name text not null,
  birth text not null,                       -- 'YYYY-MM-DD' 또는 'YYYY'
  birth_precision smallint not null default 9,
  category text not null default 'e',        -- e 연예 / s 스포츠 / b 기업
  role text not null default '',
  en_name text not null default '',
  group_id text,
  group_name text not null default '',
  image text not null default '',            -- Wikimedia Commons 파일명
  is_kr boolean not null default true,
  client_id text,
  reports integer not null default 0,
  is_hidden boolean not null default false,
  created_at timestamptz not null default now()
);
create index if not exists age_compare_custom_people_created_idx
  on public.age_compare_custom_people (created_at desc);
create index if not exists age_compare_custom_people_name_idx
  on public.age_compare_custom_people (lower(name), birth);
create index if not exists age_compare_comments_recent_idx
  on public.age_compare_comments (created_at desc) where hidden = false;

alter table public.age_compare_custom_people enable row level security;
revoke all on public.age_compare_custom_people from anon, authenticated;

-- 공개 읽기 정책 (숨김 제외) — 뷰가 security_invoker이므로 anon에도 RLS가 적용된다.
drop policy if exists age_compare_custom_people_read_public on public.age_compare_custom_people;
create policy age_compare_custom_people_read_public on public.age_compare_custom_people
  for select to anon, authenticated using (is_hidden = false);

-- 공개 컬럼만 SELECT 허용 (client_id·reports는 노출하지 않는다)
revoke all on public.age_compare_custom_people from anon, authenticated;
grant select (person_id, name, birth, birth_precision, category, role, en_name,
              group_id, group_name, image, is_kr, is_hidden, created_at)
  on public.age_compare_custom_people to anon, authenticated;

-- 공개 뷰: 숨김 제외, client_id 미노출 (security_invoker → Security Definer View 경고 없음)
create or replace view public.age_compare_custom_people_public as
  select person_id, name, birth, birth_precision, category, role, en_name,
         group_id, group_name, image, is_kr, created_at
    from public.age_compare_custom_people
   where is_hidden = false;
alter view public.age_compare_custom_people_public set (security_invoker = true);
revoke all on public.age_compare_custom_people_public from anon, authenticated;
grant select on public.age_compare_custom_people_public to anon, authenticated;

-- ── 인물 추가
create or replace function public.age_compare_add_person(
  p_name text,
  p_birth text,
  p_cat text default 'e',
  p_role text default '',
  p_client text default null,
  p_gid text default null,
  p_gname text default '',
  p_image text default '',
  p_en text default '',
  p_kr boolean default true)
returns jsonb language plpgsql security definer set search_path = public as $$
declare
  v_name text; v_birth text; v_year int; v_cat text; v_role text; v_gname text;
  v_image text; v_en text; v_pid text; v_row public.age_compare_custom_people;
begin
  if p_client is null or char_length(p_client) not between 8 and 64 then
    raise exception 'invalid_client';
  end if;

  v_name := btrim(regexp_replace(coalesce(p_name, ''), '[[:cntrl:]]', '', 'g'));
  if char_length(v_name) < 1 or char_length(v_name) > 30 then
    raise exception 'invalid_name';
  end if;

  v_birth := btrim(coalesce(p_birth, ''));
  if v_birth !~ '^[0-9]{4}(-[0-9]{2}-[0-9]{2})?$' then
    raise exception 'invalid_birth';
  end if;
  v_year := left(v_birth, 4)::int;
  if v_year < 1900 or v_year > extract(year from now())::int then
    raise exception 'invalid_birth';
  end if;

  v_cat := case when p_cat in ('e', 's', 'b') then p_cat else 'e' end;
  v_role := left(btrim(coalesce(p_role, '')), 40);
  v_gname := left(btrim(coalesce(p_gname, '')), 40);
  v_image := left(btrim(coalesce(p_image, '')), 200);
  v_en := left(btrim(coalesce(p_en, '')), 60);

  -- 같은 이름 + 같은 생일 중복 방지 (숨김 처리된 것은 제외)
  if exists (select 1 from public.age_compare_custom_people
              where lower(btrim(name)) = lower(v_name)
                and birth = v_birth
                and is_hidden = false) then
    raise exception 'duplicate_person';
  end if;

  -- 같은 브라우저 쿨타임 30초
  if exists (select 1 from public.age_compare_custom_people
              where client_id = p_client
                and created_at > now() - interval '30 seconds') then
    raise exception 'too_fast';
  end if;

  v_pid := 'u' || substr(replace(gen_random_uuid()::text, '-', ''), 1, 12);

  insert into public.age_compare_custom_people
    (person_id, name, birth, birth_precision, category, role, en_name,
     group_id, group_name, image, is_kr, client_id)
  values
    (v_pid, v_name, v_birth, case when char_length(v_birth) = 10 then 11 else 9 end,
     v_cat, v_role, v_en, nullif(btrim(coalesce(p_gid, '')), ''), v_gname,
     v_image, coalesce(p_kr, true), p_client)
  returning * into v_row;

  return jsonb_build_object(
    'person_id', v_row.person_id, 'name', v_row.name, 'birth', v_row.birth,
    'birth_precision', v_row.birth_precision, 'category', v_row.category,
    'role', v_row.role, 'en_name', v_row.en_name, 'group_id', v_row.group_id,
    'group_name', v_row.group_name, 'image', v_row.image, 'is_kr', v_row.is_kr,
    'created_at', v_row.created_at);
end $$;

-- ── 내가 추가한 인물 숨기기 (client_id 일치할 때만, 되돌릴 수 있게 soft hide)
create or replace function public.age_compare_delete_person(p_person text, p_client text)
returns boolean language plpgsql security definer set search_path = public as $$
declare v_n int;
begin
  if p_client is null or char_length(p_client) not between 8 and 64 then
    return false;
  end if;
  update public.age_compare_custom_people
     set is_hidden = true
   where person_id = p_person and client_id = p_client and is_hidden = false;
  get diagnostics v_n = row_count;
  return v_n > 0;
end $$;

-- ── 신고: 5회 누적되면 자동 숨김
create or replace function public.age_compare_report_person(p_person text)
returns integer language plpgsql security definer set search_path = public as $$
declare v_reports int;
begin
  update public.age_compare_custom_people
     set reports = reports + 1,
         is_hidden = (reports + 1) >= 5
   where person_id = p_person and is_hidden = false
  returning reports into v_reports;
  return coalesce(v_reports, 0);
end $$;

-- ── 실행 권한
revoke all on function public.age_compare_add_person(text, text, text, text, text, text, text, text, text, boolean) from public;
revoke all on function public.age_compare_delete_person(text, text) from public;
revoke all on function public.age_compare_report_person(text) from public;
grant execute on function public.age_compare_add_person(text, text, text, text, text, text, text, text, text, boolean) to anon, authenticated;
grant execute on function public.age_compare_delete_person(text, text) to anon, authenticated;
grant execute on function public.age_compare_report_person(text) to anon, authenticated;
