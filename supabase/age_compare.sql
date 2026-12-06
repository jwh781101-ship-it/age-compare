-- 스타 나이 비교 (age-compare) · 실시간 좋아요 + 한줄 답글
-- Supabase 프로젝트 oaunkxraooxlrpqupbdr 에 적용 (테이블 접두사 age_compare_)
-- 익명 방문자 기준: 쓰기는 모두 security definer RPC로만, 직접 테이블 쓰기는 막는다.

create extension if not exists pgcrypto with schema extensions;

-- ── 좋아요 집계 (공개 읽기, 실시간 구독 대상)
create table if not exists public.age_compare_likes (
  person_id text primary key,
  likes integer not null default 0,
  updated_at timestamptz not null default now()
);

-- ── 익명 1인 1표 (비공개)
create table if not exists public.age_compare_votes (
  person_id text not null,
  client_id text not null,
  voted_date date not null default (timezone('Asia/Seoul', now())::date),
  created_at timestamptz not null default now(),
  primary key (person_id, client_id, voted_date)
);
create index if not exists age_compare_votes_client_idx on public.age_compare_votes (client_id);

-- ── 한줄 답글 (비공개 테이블, 공개 뷰로만 노출)
create table if not exists public.age_compare_comments (
  id bigint generated always as identity primary key,
  person_id text not null,
  nickname text not null default '익명',
  body text not null,
  pw_hash text not null,
  client_id text,
  hidden boolean not null default false,
  created_at timestamptz not null default now()
);
create index if not exists age_compare_comments_person_idx
  on public.age_compare_comments (person_id, created_at desc);

-- ── RLS
alter table public.age_compare_likes enable row level security;
alter table public.age_compare_votes enable row level security;
alter table public.age_compare_comments enable row level security;

revoke all on public.age_compare_votes from anon, authenticated;
revoke all on public.age_compare_comments from anon, authenticated;

drop policy if exists age_compare_likes_read on public.age_compare_likes;
create policy age_compare_likes_read on public.age_compare_likes
  for select using (true);

-- ── 공개 읽기 정책 (숨김 글 제외) — 뷰를 security_invoker로 두므로 anon에도 RLS가 적용된다
--    anon이 기반 테이블을 직접 읽어도 숨김 글은 보이지 않는다.
drop policy if exists age_compare_comments_read_public on public.age_compare_comments;
create policy age_compare_comments_read_public on public.age_compare_comments
  for select to anon, authenticated using (hidden = false);

-- ── 공개 컬럼만 SELECT 허용 (pw_hash·client_id는 anon에 노출하지 않는다)
--    뷰 정의가 참조하는 컬럼(hidden 포함)까지 권한이 있어야 security_invoker 뷰가 동작한다.
revoke all on public.age_compare_comments from anon, authenticated;
grant select (id, person_id, nickname, body, hidden, created_at)
  on public.age_compare_comments to anon, authenticated;

-- ── 공개 뷰: 숨김 글 제외, 비밀번호 해시·client_id 미노출
--    security_invoker = true → Security Advisor 'Security Definer View' 오류 0건, RLS 그대로 적용
create or replace view public.age_compare_comments_public as
  select id, person_id, nickname, body, created_at
    from public.age_compare_comments
   where hidden = false;
alter view public.age_compare_comments_public set (security_invoker = true);
revoke all on public.age_compare_comments_public from anon, authenticated;
grant select on public.age_compare_comments_public to anon, authenticated;

create or replace view public.age_compare_comment_counts as
  select person_id, count(*)::int as comments
    from public.age_compare_comments
   where hidden = false
   group by person_id;
alter view public.age_compare_comment_counts set (security_invoker = true);
revoke all on public.age_compare_comment_counts from anon, authenticated;
grant select on public.age_compare_comment_counts to anon, authenticated;

-- ── 표 수 집계 트리거
create or replace function public.age_compare_sync_like() returns trigger
language plpgsql security definer set search_path = public as $$
declare pid text;
begin
  pid := coalesce(new.person_id, old.person_id);
  insert into public.age_compare_likes (person_id, likes, updated_at)
       values (pid, 0, now())
  on conflict (person_id) do nothing;
  update public.age_compare_likes
     set likes = greatest(0, likes + case when tg_op = 'INSERT' then 1 else -1 end),
         updated_at = now()
   where person_id = pid;
  return null;
end $$;

drop trigger if exists age_compare_votes_count on public.age_compare_votes;
create trigger age_compare_votes_count
  after insert or delete on public.age_compare_votes
  for each row execute function public.age_compare_sync_like();

-- ── 오늘의 응원 (같은 날 두 번은 already=true, 하트는 그대로)
create or replace function public.age_compare_toggle_like(p_person text, p_client text)
returns jsonb language plpgsql security definer set search_path = public as $$
declare v_count int; v_already boolean; v_today date;
begin
  if p_person is null or char_length(p_person) not between 1 and 120 then
    raise exception 'invalid_person';
  end if;
  if p_client is null or char_length(p_client) not between 8 and 64 then
    raise exception 'invalid_client';
  end if;
  v_today := (timezone('Asia/Seoul', now()))::date;
  select exists (select 1 from public.age_compare_votes
                  where person_id = p_person and client_id = p_client
                    and voted_date = v_today) into v_already;
  if not v_already then
    insert into public.age_compare_votes (person_id, client_id, voted_date)
         values (p_person, p_client, v_today)
    on conflict do nothing;
  end if;
  select likes into v_count from public.age_compare_likes where person_id = p_person;
  return jsonb_build_object('liked', true, 'already', v_already,
                            'likes', coalesce(v_count, 0), 'voted_date', v_today);
end $$;

-- ── 이 브라우저가 좋아요한 인물 목록
create or replace function public.age_compare_my_likes(p_client text)
returns setof text language sql security definer set search_path = public as $$
  select person_id from public.age_compare_votes
   where client_id = p_client and p_client is not null
     and voted_date = (timezone('Asia/Seoul', now()))::date;
$$;

-- ── 한줄 답글 등록
create or replace function public.age_compare_add_comment(
  p_person text, p_nick text, p_body text, p_pw text, p_client text)
returns jsonb language plpgsql security definer set search_path = public, extensions as $$
declare v_nick text; v_body text; v_id bigint;
begin
  if p_person is null or char_length(p_person) not between 1 and 120 then
    raise exception 'invalid_person';
  end if;
  if p_pw is null or p_pw !~ '^[0-9]{4}$' then
    raise exception 'invalid_pw';
  end if;
  v_body := btrim(coalesce(p_body, ''));
  if char_length(v_body) < 1 or char_length(v_body) > 150 then
    raise exception 'invalid_body';
  end if;
  v_nick := btrim(coalesce(p_nick, ''));
  if char_length(v_nick) = 0 then v_nick := '익명'; end if;
  v_nick := left(v_nick, 12);
  if p_client is not null and char_length(p_client) between 8 and 64 then
    if exists (select 1 from public.age_compare_comments
                where client_id = p_client and created_at > now() - interval '15 seconds') then
      raise exception 'too_fast';
    end if;
  else
    p_client := null;
  end if;
  insert into public.age_compare_comments (person_id, nickname, body, pw_hash, client_id)
       values (p_person, v_nick, v_body,
               extensions.crypt(p_pw, extensions.gen_salt('bf', 8)), p_client)
    returning id into v_id;
  return (select jsonb_build_object('id', id, 'person_id', person_id, 'nickname', nickname,
                                    'body', body, 'created_at', created_at)
            from public.age_compare_comments where id = v_id);
end $$;

-- ── 한줄 답글 삭제 (4자리 비밀번호 확인)
create or replace function public.age_compare_delete_comment(p_id bigint, p_pw text)
returns boolean language plpgsql security definer set search_path = public, extensions as $$
declare v_hash text;
begin
  select pw_hash into v_hash from public.age_compare_comments where id = p_id;
  if v_hash is null then return false; end if;
  if extensions.crypt(coalesce(p_pw, ''), v_hash) <> v_hash then return false; end if;
  delete from public.age_compare_comments where id = p_id;
  return true;
end $$;

-- ── 실행 권한 (PUBLIC 기본 권한 회수 후 anon/authenticated만)
revoke all on function public.age_compare_sync_like() from public;
revoke all on function public.age_compare_toggle_like(text, text) from public;
revoke all on function public.age_compare_my_likes(text) from public;
revoke all on function public.age_compare_add_comment(text, text, text, text, text) from public;
revoke all on function public.age_compare_delete_comment(bigint, text) from public;
grant execute on function public.age_compare_toggle_like(text, text) to anon, authenticated;
grant execute on function public.age_compare_my_likes(text) to anon, authenticated;
grant execute on function public.age_compare_add_comment(text, text, text, text, text) to anon, authenticated;
grant execute on function public.age_compare_delete_comment(bigint, text) to anon, authenticated;

-- ── 좋아요 집계 실시간 발행
do $$
begin
  if not exists (select 1 from pg_publication_tables
                  where pubname = 'supabase_realtime'
                    and schemaname = 'public'
                    and tablename = 'age_compare_likes') then
    alter publication supabase_realtime add table public.age_compare_likes;
  end if;
end $$;
