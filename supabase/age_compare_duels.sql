-- 스타 나이 비교 (naistar.kr) · 동갑 스타 1:1 대결 투표
-- Supabase 프로젝트 oaunkxraooxlrpqupbdr 에 적용. 테이블 접두사 age_compare_ 규칙 준수.
-- 비로그인 client_id 기준 매치·하루 1표. 쓰기는 security definer RPC로만, 집계표만 공개 읽기.

-- ── 투표 원장 (비공개)
create table if not exists public.age_compare_duel_votes (
  duel_key text not null,                       -- 'YYYYMMDD:사람A:사람B' (KST 오늘)
  side text not null check (side in ('a', 'b')),
  client_id text not null,
  voted_date date not null default (timezone('Asia/Seoul', now())::date),
  created_at timestamptz not null default now(),
  primary key (duel_key, client_id, voted_date)
);
create index if not exists age_compare_duel_votes_client_idx
  on public.age_compare_duel_votes (client_id, voted_date);

-- ── 실시간 집계 (공개 읽기 + Realtime 구독)
create table if not exists public.age_compare_duel_tally (
  duel_key text primary key,
  a_votes integer not null default 0,
  b_votes integer not null default 0,
  updated_at timestamptz not null default now()
);

-- ── RLS
alter table public.age_compare_duel_votes enable row level security;
alter table public.age_compare_duel_tally enable row level security;

revoke all on public.age_compare_duel_votes from anon, authenticated;
revoke all on public.age_compare_duel_tally from anon, authenticated;
grant select on public.age_compare_duel_tally to anon, authenticated;

drop policy if exists age_compare_duel_tally_read on public.age_compare_duel_tally;
create policy age_compare_duel_tally_read on public.age_compare_duel_tally
  for select using (true);

-- ── 투표가 들어오면 집계표를 갱신
create or replace function public.age_compare_duel_sync() returns trigger
language plpgsql security definer set search_path = public as $$
declare v_key text; v_side text;
begin
  v_key := coalesce(new.duel_key, old.duel_key);
  v_side := coalesce(new.side, old.side);
  insert into public.age_compare_duel_tally (duel_key)
       values (v_key)
  on conflict (duel_key) do nothing;
  update public.age_compare_duel_tally
     set a_votes = greatest(0, a_votes + case
           when tg_op = 'INSERT' and v_side = 'a' then 1
           when tg_op = 'DELETE' and v_side = 'a' then -1 else 0 end),
         b_votes = greatest(0, b_votes + case
           when tg_op = 'INSERT' and v_side = 'b' then 1
           when tg_op = 'DELETE' and v_side = 'b' then -1 else 0 end),
         updated_at = now()
   where duel_key = v_key;
  return null;
end $$;

drop trigger if exists age_compare_duel_votes_count on public.age_compare_duel_votes;
create trigger age_compare_duel_votes_count
  after insert or delete on public.age_compare_duel_votes
  for each row execute function public.age_compare_duel_sync();

-- ── 투표 (매치·하루에 client_id 1표, 두 번째부터는 기존 표를 그대로 돌려준다)
create or replace function public.age_compare_duel_vote(
  p_duel text, p_side text, p_client text)
returns jsonb language plpgsql security definer set search_path = public as $$
declare v_today date; v_prev text; v_side text; v_a int; v_b int;
begin
  if p_side is null or p_side not in ('a', 'b') then
    raise exception 'invalid_side';
  end if;
  if p_client is null or char_length(p_client) not between 8 and 64 then
    raise exception 'invalid_client';
  end if;
  if p_duel is null or char_length(p_duel) not between 8 and 220 then
    raise exception 'invalid_duel';
  end if;
  v_today := (timezone('Asia/Seoul', now()))::date;
  -- 오늘(KST) 매치 키만 받는다: 'YYYYMMDD:...'
  if left(p_duel, 9) <> (to_char(v_today, 'YYYYMMDD') || ':') then
    raise exception 'invalid_duel';
  end if;

  select side into v_prev
    from public.age_compare_duel_votes
   where duel_key = p_duel and client_id = p_client and voted_date = v_today;

  if v_prev is null then
    insert into public.age_compare_duel_votes (duel_key, side, client_id, voted_date)
         values (p_duel, p_side, p_client, v_today)
    on conflict do nothing;
    select side into v_side
      from public.age_compare_duel_votes
     where duel_key = p_duel and client_id = p_client and voted_date = v_today;
  else
    v_side := v_prev;
  end if;

  select a_votes, b_votes into v_a, v_b
    from public.age_compare_duel_tally where duel_key = p_duel;

  return jsonb_build_object(
    'a', coalesce(v_a, 0), 'b', coalesce(v_b, 0),
    'my_side', v_side, 'already', v_prev is not null);
end $$;

-- ── 이 브라우저가 오늘 어느 매치에 어느 쪽으로 투표했는지
create or replace function public.age_compare_duel_my_votes(p_client text)
returns jsonb language sql security definer set search_path = public as $$
  select coalesce(jsonb_object_agg(duel_key, side), '{}'::jsonb)
    from public.age_compare_duel_votes
   where p_client is not null
     and char_length(p_client) between 8 and 64
     and client_id = p_client
     and voted_date = (timezone('Asia/Seoul', now()))::date;
$$;

-- ── 실행 권한
revoke all on function public.age_compare_duel_sync() from public;
revoke all on function public.age_compare_duel_vote(text, text, text) from public;
revoke all on function public.age_compare_duel_my_votes(text) from public;
grant execute on function public.age_compare_duel_vote(text, text, text) to anon, authenticated;
grant execute on function public.age_compare_duel_my_votes(text) to anon, authenticated;

-- ── 집계표 실시간 발행
do $$
begin
  if not exists (select 1 from pg_publication_tables
                  where pubname = 'supabase_realtime'
                    and schemaname = 'public'
                    and tablename = 'age_compare_duel_tally') then
    alter publication supabase_realtime add table public.age_compare_duel_tally;
  end if;
end $$;
