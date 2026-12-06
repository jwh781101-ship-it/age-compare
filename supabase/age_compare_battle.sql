-- 나이스타(naistar.kr) · 주간 응원 배틀 (KBO 구단 / 아이돌 그룹)
-- Supabase 프로젝트 oaunkxraooxlrpqupbdr 에 적용. 테이블 접두사 age_compare_ 규칙 준수.
-- 비로그인 client_id 기준 '종류별 하루 1표', 이번 주(월요일 시작, KST) 합계를 실시간 집계.
-- 쓰기는 security definer RPC로만, 집계표만 공개 읽기(RLS 정책 적용 → Security Advisor 에러 0건 유지).

-- ── 투표 원장 (비공개)
create table if not exists public.age_compare_battle_votes (
  week_key date not null,                        -- 이번 주 월요일(KST) 'YYYY-MM-DD'
  kind text not null check (kind in ('bb', 'group')),
  team text not null,                            -- 구단 코드(KIA) 또는 그룹 id(Q...) / 이름
  client_id text not null,
  voted_date date not null default (timezone('Asia/Seoul', now()))::date,
  created_at timestamptz not null default now(),
  primary key (week_key, kind, client_id, voted_date)
);
create index if not exists age_compare_battle_votes_team_idx
  on public.age_compare_battle_votes (week_key, kind, team);

-- ── 주간 실시간 집계 (공개 읽기 + Realtime 구독)
create table if not exists public.age_compare_battle_tally (
  week_key date not null,
  kind text not null,
  team text not null,
  votes integer not null default 0,
  updated_at timestamptz not null default now(),
  primary key (week_key, kind, team)
);

-- ── RLS
alter table public.age_compare_battle_votes enable row level security;
alter table public.age_compare_battle_tally enable row level security;

revoke all on public.age_compare_battle_votes from anon, authenticated;
revoke all on public.age_compare_battle_tally from anon, authenticated;
grant select on public.age_compare_battle_tally to anon, authenticated;

drop policy if exists age_compare_battle_tally_read on public.age_compare_battle_tally;
create policy age_compare_battle_tally_read on public.age_compare_battle_tally
  for select using (true);

-- ── 투표가 들어오면 집계표를 갱신
create or replace function public.age_compare_battle_sync() returns trigger
language plpgsql security definer set search_path = public as $$
declare v_week date; v_kind text; v_team text;
begin
  v_week := coalesce(new.week_key, old.week_key);
  v_kind := coalesce(new.kind, old.kind);
  v_team := coalesce(new.team, old.team);
  insert into public.age_compare_battle_tally (week_key, kind, team)
       values (v_week, v_kind, v_team)
  on conflict (week_key, kind, team) do nothing;
  update public.age_compare_battle_tally
     set votes = greatest(0, votes + case when tg_op = 'INSERT' then 1 else -1 end),
         updated_at = now()
   where week_key = v_week and kind = v_kind and team = v_team;
  return null;
end $$;

drop trigger if exists age_compare_battle_votes_count on public.age_compare_battle_votes;
create trigger age_compare_battle_votes_count
  after insert or delete on public.age_compare_battle_votes
  for each row execute function public.age_compare_battle_sync();

-- ── 응원 투표 (종류별 하루 1표, 같은 날 두 번째는 기존 표를 그대로 돌려준다)
create or replace function public.age_compare_battle_vote(
  p_week date, p_kind text, p_team text, p_client text)
returns jsonb language plpgsql security definer set search_path = public as $$
declare v_week date; v_today date; v_prev text; v_team text; v_tally jsonb;
begin
  if p_kind is null or p_kind not in ('bb', 'group') then
    raise exception 'invalid_kind';
  end if;
  if p_team is null or char_length(p_team) not between 1 and 80 then
    raise exception 'invalid_team';
  end if;
  if p_client is null or char_length(p_client) not between 8 and 64 then
    raise exception 'invalid_client';
  end if;
  v_week := date_trunc('week', (timezone('Asia/Seoul', now()))::date)::date;
  if p_week is null or p_week <> v_week then
    raise exception 'invalid_week';
  end if;
  v_today := (timezone('Asia/Seoul', now()))::date;

  select team into v_prev
    from public.age_compare_battle_votes
   where week_key = v_week and kind = p_kind and client_id = p_client and voted_date = v_today;

  if v_prev is null then
    insert into public.age_compare_battle_votes (week_key, kind, team, client_id, voted_date)
         values (v_week, p_kind, p_team, p_client, v_today)
    on conflict do nothing;
    select team into v_team
      from public.age_compare_battle_votes
     where week_key = v_week and kind = p_kind and client_id = p_client and voted_date = v_today;
  else
    v_team := v_prev;
  end if;

  select coalesce(jsonb_object_agg(team, votes), '{}'::jsonb) into v_tally
    from public.age_compare_battle_tally
   where week_key = v_week and kind = p_kind;

  return jsonb_build_object(
    'my_team', v_team, 'already', v_prev is not null, 'tally', coalesce(v_tally, '{}'::jsonb));
end $$;

-- ── 이 브라우저가 오늘 어느 팀에 투표했는지 (종류별)
create or replace function public.age_compare_battle_my_votes(p_client text)
returns jsonb language sql security definer set search_path = public as $$
  select coalesce(jsonb_object_agg(kind, team), '{}'::jsonb)
    from public.age_compare_battle_votes
   where p_client is not null
     and char_length(p_client) between 8 and 64
     and client_id = p_client
     and week_key = date_trunc('week', (timezone('Asia/Seoul', now()))::date)::date
     and voted_date = (timezone('Asia/Seoul', now()))::date;
$$;

-- ── 실행 권한
revoke all on function public.age_compare_battle_sync() from public;
revoke all on function public.age_compare_battle_vote(date, text, text, text) from public;
revoke all on function public.age_compare_battle_my_votes(text) from public;
grant execute on function public.age_compare_battle_vote(date, text, text, text) to anon, authenticated;
grant execute on function public.age_compare_battle_my_votes(text) to anon, authenticated;

-- ── 집계표 실시간 발행
do $$
begin
  if not exists (select 1 from pg_publication_tables
                  where pubname = 'supabase_realtime'
                    and schemaname = 'public'
                    and tablename = 'age_compare_battle_tally') then
    alter publication supabase_realtime add table public.age_compare_battle_tally;
  end if;
end $$;
