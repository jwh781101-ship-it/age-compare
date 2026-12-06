-- 2026-12-06 · 나이스타 공개 뷰 3건 Security Definer View 해소
-- Supabase 프로젝트 oaunkxraooxlrpqupbdr 에 실제 적용한 SQL (SQL Editor, 2026-12-06 09:52 KST).
--
-- 대상 뷰
--   public.age_compare_comments_public
--   public.age_compare_comment_counts
--   public.age_compare_custom_people_public
--
-- 바뀐 점
--   1) 세 뷰를 security_invoker = true 로 전환 → Security Advisor 'Security Definer View' 오류 0건.
--   2) 기반 테이블에 공개 읽기 RLS 정책(숨김 제외)을 추가하고 공개 컬럼만 SELECT 허용.
--      · age_compare_comments      : pw_hash, client_id 는 anon 권한 없음(기존 뷰의 목적 유지)
--      · age_compare_custom_people : client_id, reports 는 anon 권한 없음
--      · hidden / is_hidden 은 뷰 정의가 참조하므로 권한만 주고, RLS 정책이 숨김 행을 걸러 낸다.
--   3) 뷰 권한을 SELECT 만 남김. (Supabase 기본 권한 때문에 뷰에 anon INSERT/UPDATE/DELETE/TRUNCATE 가
--      붙어 있어, security definer 뷰일 때는 뷰를 통해 원본 행을 고칠 수 있는 통로였다.)
--
-- 적용 후 확인 (anon 키 REST 호출, 2026-12-06)
--   · 세 뷰 GET 200, 댓글·댓글수·공용 인물 정상 조회
--   · age_compare_comments?select=pw_hash → 401 permission denied
--   · age_compare_custom_people?select=client_id → 401 permission denied
--   · 트랜잭션 안에서 anon 역할로 확인: 숨김 댓글·숨김 인물 미노출, 뷰 INSERT/DELETE/UPDATE 권한 false
--   · Security Advisor Rerun linter → Errors 0 / Warnings 26 / Info 9

begin;

-- (1) 공개 읽기 정책 (숨김 제외)
drop policy if exists age_compare_comments_read_public on public.age_compare_comments;
create policy age_compare_comments_read_public on public.age_compare_comments
  for select to anon, authenticated using (hidden = false);

drop policy if exists age_compare_custom_people_read_public on public.age_compare_custom_people;
create policy age_compare_custom_people_read_public on public.age_compare_custom_people
  for select to anon, authenticated using (is_hidden = false);

-- (2) 공개 컬럼만 SELECT 허용
revoke all on public.age_compare_comments from anon, authenticated;
grant select (id, person_id, nickname, body, hidden, created_at)
  on public.age_compare_comments to anon, authenticated;

revoke all on public.age_compare_custom_people from anon, authenticated;
grant select (person_id, name, birth, birth_precision, category, role, en_name,
              group_id, group_name, image, is_kr, is_hidden, created_at)
  on public.age_compare_custom_people to anon, authenticated;

-- (3) 뷰를 호출자 권한으로 실행 + 읽기 전용 권한만
alter view public.age_compare_comments_public set (security_invoker = true);
alter view public.age_compare_comment_counts set (security_invoker = true);
alter view public.age_compare_custom_people_public set (security_invoker = true);

revoke all on public.age_compare_comments_public from anon, authenticated;
revoke all on public.age_compare_comment_counts from anon, authenticated;
revoke all on public.age_compare_custom_people_public from anon, authenticated;
grant select on public.age_compare_comments_public to anon, authenticated;
grant select on public.age_compare_comment_counts to anon, authenticated;
grant select on public.age_compare_custom_people_public to anon, authenticated;

commit;

notify pgrst, 'reload schema';
