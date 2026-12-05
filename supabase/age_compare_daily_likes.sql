-- 스타 나이 비교 (naistar.kr) · 하트를 '인물당 하루 1회(한국시간 0시 초기화)' 응원으로 변경
-- 기존: 브라우저당 평생 1표(토글) → 변경: KST 날짜별 1표, 누적 하트는 계속 증가
-- Supabase 프로젝트 oaunkxraooxlrpqupbdr 에 적용.

alter table public.age_compare_votes add column if not exists voted_date date;
update public.age_compare_votes
   set voted_date = (timezone('Asia/Seoul', created_at))::date
 where voted_date is null;
alter table public.age_compare_votes
  alter column voted_date set default (timezone('Asia/Seoul', now())::date);
alter table public.age_compare_votes alter column voted_date set not null;

alter table public.age_compare_votes drop constraint if exists age_compare_votes_pkey;
alter table public.age_compare_votes add primary key (person_id, client_id, voted_date);
create index if not exists age_compare_votes_day_idx
  on public.age_compare_votes (voted_date);

-- 오늘의 응원 보내기 (같은 날 두 번은 already=true, 하트는 그대로)
create or replace function public.age_compare_toggle_like(p_person text, p_client text)
returns jsonb language plpgsql security definer set search_path = public as $$
declare
  v_liked boolean; v_count int; v_already boolean; v_today date;
begin
  if p_person is null or char_length(p_person) not between 1 and 120 then
    raise exception 'invalid_person';
  end if;
  if p_client is null or char_length(p_client) not between 8 and 64 then
    raise exception 'invalid_client';
  end if;
  v_today := (timezone('Asia/Seoul', now()))::date;

  select exists (select 1 from public.age_compare_votes
                  where person_id = p_person
                    and client_id = p_client
                    and voted_date = v_today)
    into v_already;

  if not v_already then
    insert into public.age_compare_votes (person_id, client_id, voted_date)
         values (p_person, p_client, v_today)
    on conflict do nothing;
  end if;

  select likes into v_count from public.age_compare_likes where person_id = p_person;
  return jsonb_build_object('liked', true, 'already', v_already,
                            'likes', coalesce(v_count, 0), 'voted_date', v_today);
end $$;

-- 오늘 이 브라우저가 응원한 인물 목록
create or replace function public.age_compare_my_likes(p_client text)
returns setof text language sql security definer set search_path = public as $$
  select person_id from public.age_compare_votes
   where client_id = p_client
     and p_client is not null
     and voted_date = (timezone('Asia/Seoul', now()))::date;
$$;

revoke all on function public.age_compare_toggle_like(text, text) from public;
revoke all on function public.age_compare_my_likes(text) from public;
grant execute on function public.age_compare_toggle_like(text, text) to anon, authenticated;
grant execute on function public.age_compare_my_likes(text) to anon, authenticated;
