#!/usr/bin/env python3
"""나이스타 정적 SEO 페이지 생성기.

people.json / idols.json / baseball.json 을 읽어 다음 페이지를 만든다.
  star/{id}/index.html    인물·멤버·선수 (이름·나이·생일·동갑 스타)
  year/{year}/index.html  출생연도별 목록
  team/{code}/index.html  KBO 구단별 선수 나이 순위
  group/{id}/index.html   아이돌 그룹 멤버 나이 사다리
  og/**/*.png             1200x630 공유 미리보기 이미지 (구단·연도·그룹)
  sitemap.xml             전체 URL

사용법: python3 tools/gen_static_pages.py
"""
import difflib
import hashlib
import html
import json
import math
import os
import re
import shutil
import sys
import unicodedata
import zlib
from datetime import date
from urllib.parse import quote

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = 'https://naistar.kr'
KIMG = 'https://6ptotvmi5753.edge.naverncp.com/KBO_IMAGE/'
FONT = next((p for p in ('/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.otf',
                         '/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.ttf')
             if os.path.exists(p)), '/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.ttf')
TODAY = date(2026, 12, 25)  # 빌드 기준일(사이트 데이터 버전과 함께 갱신)
THIS_YEAR = TODAY.year

TCOL = {'NC': '#315288', 'SS': '#074CA1', 'KT': '#2B2B2B', 'HT': '#EA0029', 'LG': '#C30452',
        'OB': '#131230', 'SK': '#CE0E2D', 'LT': '#041E42', 'HH': '#FF6600', 'WO': '#7B1C3A'}

CAT_ICON = {'e': '🎬', 's': '⚽', 'b': '💼'}


# ── helpers ────────────────────────────────────────────────────────────────
def esc(s):
    return html.escape(str(s if s is not None else ''), quote=True)


def birth_parse(b):
    if not isinstance(b, str) or len(b) != 10 or b[4] != '-':
        return None
    try:
        y, m, d = int(b[:4]), int(b[5:7]), int(b[8:10])
    except ValueError:
        return None
    if not (1 <= m <= 12 and 1 <= d <= 31):
        return None
    return y, m, d


def age_now(b, death=''):
    p = birth_parse(b)
    if not p:
        return None
    y, m, d = p
    end = TODAY
    if death:
        try:
            end = date.fromisoformat(death[:10])
        except ValueError:
            end = TODAY
    a = end.year - y
    if (end.month, end.day) < (m, d):
        a -= 1
    return a


def birth_text(b):
    p = birth_parse(b)
    if not p:
        return ''
    y, m, d = p
    return f'{y}.{m:02d}.{d:02d}'


def mmdd(b):
    p = birth_parse(b)
    return f'{p[1]}월 {p[2]}일' if p else ''


def photo_url(e, w=320):
    if e.get('img'):
        return 'https://commons.wikimedia.org/wiki/Special:FilePath/' + quote(e['img'], safe='') + f'?width={w}'
    if e.get('kbo') and not e.get('np'):  # np: KBO 홈페이지에 사진 없음(앱과 동일 처리)
        return f'{KIMG}person/middle/2026/{e["kbo"]}.jpg'
    return ''


def og_url(kind, slug):
    return f'{SITE}/og/{kind}/{slug}.png'


def slug_of(s):
    return re.sub(r'[^A-Za-z0-9_-]+', '_', str(s))


def norm(s):
    return unicodedata.normalize('NFC', str(s or ''))


def josa(word, pair):
    """받침에 따라 조사를 고른다. pair=(받침 있을 때, 없을 때) 예: ('은','는')

    끝의 괄호 설명은 건너뛰고(예: '김남준(RM)' → '김남준'), 영문·숫자로 끝나면
    읽는 소리로 판단한다(RM → '엠' 받침, T.O.P → '피' 받침 없음, 3 → '삼' 받침)."""
    w = re.sub(r'\s*\([^()]*\)\s*$', '', str(word or '')).strip()
    w = re.sub(r'[\s.·!?\-~]+$', '', w)
    if not w:
        return pair[1]
    ch = w[-1]
    c = ord(ch)
    if 0xAC00 <= c <= 0xD7A3:
        return pair[0] if (c - 0xAC00) % 28 else pair[1]
    if ch.isdigit():
        return pair[0] if ch in '013678' else pair[1]
    if ch.isascii() and ch.isalpha():
        return pair[0] if ch.upper() in 'LMNR' else pair[1]
    return pair[1]


# 위키데이터 직업 표기 정리: 같은 뜻의 배우 표기를 하나로 묶고 중복을 없앤다.
ROLE_ALIAS = {'영화 배우': '배우', '텔레비전 배우': '배우', 'TV 배우': '배우', '연극 배우': '배우',
              '뮤지컬 배우': '배우', '아역 배우': '배우', '기업가': '사업가', '스타': ''}


def norm_role(r):
    out = []
    for part in str(r or '').split('·'):
        p = ROLE_ALIAS.get(part.strip(), part.strip())
        if p and p not in out:
            out.append(p)
    return ' · '.join(out)


# 성(姓)으로 시작하는 세 글자 본명 + 영문 활동명이 따로 있는 아이돌은 활동명을 같이 보여 준다.
SURNAMES = set('김이박최정강조윤장임한오서신권황안송류전홍고문양손배백허유남심노하곽성차주우구민진나지엄채원천방공현함변염여추도소석선설마길연위표명기반왕금옥육인맹제모탁국어은편용예경봉사부가복태목형피두감음빈동온호범좌팽승간상갈시')


_RR_CHO = ['g', 'kk', 'n', 'd', 'tt', 'r', 'm', 'b', 'pp', 's', 'ss', '', 'j', 'jj', 'ch', 'k', 't', 'p', 'h']
_RR_JUNG = ['a', 'ae', 'ya', 'yae', 'eo', 'e', 'yeo', 'ye', 'o', 'wa', 'wae', 'oe', 'yo', 'u', 'wo', 'we', 'wi',
            'yu', 'eu', 'ui', 'i']
_RR_JONG = ['', 'k', 'k', 'k', 'n', 'n', 'n', 't', 'l', 'k', 'm', 'l', 'l', 'l', 'p', 'l', 'm', 'p', 'p', 't', 't',
            'ng', 't', 't', 'k', 't', 'p', 't']


# 성씨 글자로 시작하지만 본명이 아니라 영어 활동명을 한글로 적은 이름(예외 목록)
NOT_REAL_NAME = {'선데이', '제이콥'}


def romanize(s):
    """국어의 로마자 표기법을 단순 적용(음운 변화 무시). 영문명이 한글 이름을 옮긴 것인지 비교할 때만 쓴다."""
    out = []
    for ch in s:
        c = ord(ch) - 0xAC00
        if 0 <= c < 11172:
            out.append(_RR_CHO[c // 588] + _RR_JUNG[(c % 588) // 28] + _RR_JONG[c % 28])
    return ''.join(out)


def stage_name(name, en):
    """아이돌 멤버 이름이 본명(성+이름 세 글자)이고, 영문명이 그 이름을 옮긴 게 아닌
    별도 활동명(RM, Zeze 등)이면 그 활동명. Haewon(오해원)·Momoka(모모카)처럼 이름을 옮긴 것은 제외."""
    if name in NOT_REAL_NAME:
        return ''
    if not (re.fullmatch(r'[가-힣]{3}', name or '') and name[0] in SURNAMES
            and en and re.fullmatch(r'[A-Za-z][A-Za-z.\'&]*', en)):
        return ''
    key = re.sub(r'[^a-z]', '', en.lower())
    for cand in (romanize(name), romanize(name[1:]), romanize(name[2:])):
        if difflib.SequenceMatcher(None, key, cand).ratio() >= 0.6:
            return ''
    return en


def display_name(e):
    """제목·본문 표시용 이름. 예: 김남준 → 김남준(RM)"""
    return f'{e["name"]}({e["stage"]})' if e.get('stage') else e['name']


# ── 인물별 계산 정보(띠·별자리·다음 생일 등) ──────────────────────────────────
TTI = ['원숭이', '닭', '개', '돼지', '쥐', '소', '호랑이', '토끼', '용', '뱀', '말', '양']  # 연도 % 12
SIGNS = [((1, 20), '염소자리'), ((2, 19), '물병자리'), ((3, 21), '물고기자리'), ((4, 20), '양자리'),
         ((5, 21), '황소자리'), ((6, 22), '쌍둥이자리'), ((7, 23), '게자리'), ((8, 23), '사자자리'),
         ((9, 23), '처녀자리'), ((10, 23), '천칭자리'), ((11, 23), '전갈자리'), ((12, 22), '사수자리'),
         ((13, 1), '염소자리')]


def tti(y):
    """띠(양력 출생연도 기준)."""
    return TTI[y % 12]


def star_sign(m, d):
    for (mm, dd), name in SIGNS:
        if (m, d) < (mm, dd):
            return name
    return ''


def next_birthday(b):
    """(다음 생일 날짜, 몇 번째 생일)."""
    y, m, d = birth_parse(b)
    for yy in (TODAY.year, TODAY.year + 1):
        try:
            nd = date(yy, m, d)
        except ValueError:  # 2월 29일생
            nd = date(yy, 3, 1)
        if nd >= TODAY:
            return nd, yy - y
    return None, None


def label_of(e):
    """'비슷한 나이의 ○○' 묶음에 쓰는 분야 이름."""
    if e['kind'] == 'bb':
        return '야구 선수'
    if e.get('group'):
        return '아이돌'
    return (e.get('role') or '').split(' · ')[0]


def title_role(e):
    """스타 페이지 <title>에 넣을 대표 직업 한 개(간결하게). """
    if e['kind'] == 'bb':
        return '야구 선수'  # role 은 'NC · 투수' 같은 구단·포지션이라 직업으로 쓴다
    role = (e.get('role') or '').split(' · ')[0].strip()
    if role:
        return role
    if e['kind'] == 'idol' or e.get('group'):
        return '아이돌'
    return ''


def index_score(e):
    """검색 색인 여부 점수. 4점 이상만 색인(sitemap 포함), 나머지는 noindex,follow.
    정보가 빈약한 페이지가 대량으로 색인되면 사이트 전체 품질 평가가 떨어지므로 걸러낸다."""
    s = 0
    if e['korean']:
        s += 3
    if e.get('group') or e['kind'] == 'bb':
        s += 2
    if photo_url(e):
        s += 1
    if e.get('prec', 1):
        s += 1
    if e.get('role'):
        s += 1
    return s


LEADS = [
    '{n}{eun} {b}생으로 {a}입니다.',
    '{n}{eun} {y}년 {md}에 태어나 올해 {a}입니다.',
    '{b}에 태어난 {n}{eun} 현재 {a}입니다.',
    '{n}의 생년월일은 {b}이고, 나이는 {a}입니다.',
]


def pick(seq, key):
    return seq[zlib.crc32(str(key).encode()) % len(seq)]


# ── load data ──────────────────────────────────────────────────────────────
def load():
    people_raw = json.load(open(os.path.join(ROOT, 'people.json'), encoding='utf-8'))
    idols_raw = json.load(open(os.path.join(ROOT, 'idols.json'), encoding='utf-8'))
    bb_raw = json.load(open(os.path.join(ROOT, 'baseball.json'), encoding='utf-8'))

    stars = {}
    by_year = {}

    def add(e):
        if not birth_parse(e['birth']):
            return
        if e['id'] in stars:
            return
        stars[e['id']] = e
        by_year.setdefault(int(e['birth'][:4]), []).append(e)

    for y, lst in people_raw.items():
        for p in lst:
            add({
                'id': norm(p.get('i')), 'name': norm(p.get('n')), 'en': norm(p.get('e')),
                'birth': p.get('b') or '', 'death': p.get('d') or '',
                'role': norm_role(norm(p.get('r'))), 'cat': p.get('c') or 'e',
                'korean': bool(p.get('k')), 'img': p.get('im') or '', 'kbo': '',
                'kind': 'person', 'group': None, 'team': None,
                'prec': 1 if p.get('x', 1) else 0, 'lic': p.get('lic') or '', 'au': p.get('au') or '',
            })

    groups = []
    group_list = idols_raw.get('groups', []) if isinstance(idols_raw, dict) else idols_raw
    for g in group_list:
        members = []
        for m in g.get('m', []):
            e = {
                'id': norm(m.get('i')), 'name': norm(m.get('n')), 'en': norm(m.get('e')),
                'birth': m.get('b') or '', 'death': m.get('d') or '', 'role': '',
                'cat': 'e', 'korean': True, 'img': m.get('im') or '', 'kbo': '',
                'kind': 'idol', 'group': (norm(g.get('n')), g.get('id')), 'team': None,
                'prec': 1 if m.get('x', 1) else 0, 'lic': m.get('lic') or '', 'au': m.get('au') or '',
            }
            stage = stage_name(e['name'], e['en'])
            if stage:
                e['stage'] = stage
                if e['id'] in stars:  # people.json 에 일반 인물로 먼저 들어간 멤버에도 활동명을 붙인다
                    stars[e['id']].setdefault('stage', stage)
            if e['id'] in stars and not stars[e['id']].get('group'):
                stars[e['id']]['group'] = e['group']  # 일반 인물로 먼저 들어간 멤버도 그룹과 연결
            add(e)
            members.append(e)
        groups.append({'id': g.get('id'), 'name': norm(g.get('n')), 'inc': g.get('inc') or '', 'sl': g.get('sl') or 0,
                       'members': [m for m in members if birth_parse(m['birth'])]})

    teams = bb_raw.get('teams', [])
    for p in bb_raw.get('players', []):
        tcode = p.get('t')
        tname = next((t['n'] for t in teams if t['c'] == tcode), tcode)
        tshort = next((t['s'] for t in teams if t['c'] == tcode), tcode)
        add({
            'id': norm('kbo' + str(p.get('i'))), 'name': norm(p.get('n')), 'en': '',
            'birth': p.get('b') or '', 'death': '', 'role': f'{tshort} · {p.get("p") or ""}',
            'cat': 's', 'korean': True, 'img': p.get('w') or '',
            'kbo': p.get('i'), 'kind': 'bb', 'group': None,
            'team': (tcode, tname, tshort), 'pos': p.get('p') or '', 'no': p.get('no') or '',
            'h': p.get('h') or '', 'np': p.get('np') or 0,
            'prec': 1, 'lic': p.get('lic') or '', 'au': p.get('au') or '',
        })

    # 사진 저작자·라이선스(tools/fill_photos.py 가 만듦)
    try:
        credits = json.load(open(os.path.join(ROOT, 'tools', 'photo_credits.json'), encoding='utf-8'))
    except (OSError, ValueError):
        credits = {}
    for e in stars.values():
        c = credits.get(e.get('img') or '')
        if c and not (e.get('au') or e.get('lic')):
            e['au'], e['lic'] = html.unescape(c[0]), html.unescape(c[1])

    return stars, by_year, groups, teams


# ── ranking for "same-age" lists ───────────────────────────────────────────
def rank_key(e):
    return (
        0 if e['korean'] else 1,
        0 if e.get('img') else 1,
        0 if e['kind'] == 'idol' else 1,
        e['name'],
    )


# ── HTML pieces ────────────────────────────────────────────────────────────
CSS = """
:root{--ink:#1F1B3A;--mute:#6F6A8A;--line:#E6E2FA;--main:#6C4DFF;--bg:#F7F5FF}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo","Noto Sans KR","Malgun Gothic",sans-serif;line-height:1.62}
a{color:var(--main);text-decoration:none}a:hover{text-decoration:underline}
.wrap{max-width:52rem;margin:0 auto;padding:0 1rem}
header.top{background:linear-gradient(135deg,#4B2BD6,#7A4CFF 55%,#FF5FA2);color:#fff;padding:.9rem 0}
header.top .wrap{display:flex;align-items:center;gap:.6rem}
header.top b{font-size:1.1rem;letter-spacing:-.03em}
header.top .open{margin-left:auto;background:#fff;color:#5B3BE8;border-radius:999px;padding:.42rem .9rem;font-weight:900;font-size:.82rem;white-space:nowrap}
.crumb{font-size:.78rem;color:var(--mute);margin:1rem 0 .3rem}
h1{font-size:1.55rem;letter-spacing:-.04em;margin:.2rem 0 .5rem}
.lead{color:#4A4566;font-size:.95rem;margin:0 0 1rem}
.hero{display:flex;gap:1rem;background:#fff;border:1px solid var(--line);border-radius:1rem;padding:1rem;box-shadow:0 8px 22px rgba(60,40,140,.07);align-items:center;flex-wrap:wrap}
.hero .ph{width:7.2rem;height:9rem;border-radius:.8rem;overflow:hidden;background:linear-gradient(135deg,#7C5CFF,#FF8FC0);flex:none;display:grid;place-items:center;color:#fff;font-weight:900;font-size:2.2rem}
.hero .ph img{width:100%;height:100%;object-fit:cover;object-position:50% 20%}
.hero .info{flex:1;min-width:12rem}
.hero .info b{font-size:1.15rem;display:block}
.hero .info .r{color:var(--mute);font-size:.86rem}
.hero .info dl{display:grid;grid-template-columns:auto 1fr;gap:.15rem .7rem;margin:.6rem 0 0;font-size:.9rem}
.hero .info dt{color:var(--mute);font-weight:700}
.hero .info dd{margin:0;font-weight:800}
.btn{display:inline-block;background:linear-gradient(135deg,#6C4DFF,#A24DFF);color:#fff!important;border-radius:.8rem;padding:.62rem 1rem;font-weight:900;font-size:.9rem;box-shadow:0 8px 20px rgba(108,77,255,.25);text-decoration:none!important}
section{background:#fff;border:1px solid var(--line);border-radius:1rem;padding:1rem;margin:1rem 0;box-shadow:0 8px 22px rgba(60,40,140,.06)}
section h2{font-size:1.05rem;margin:.1rem 0 .7rem;letter-spacing:-.03em}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(9rem,1fr));gap:.6rem;padding:0;margin:0;list-style:none}
.cards li{background:#FBFAFF;border:1px solid var(--line);border-radius:.8rem;overflow:hidden}
.cards a{display:block;color:inherit;text-decoration:none!important}
.cards .th{position:relative;display:grid;place-items:center;height:6.4rem;background:linear-gradient(135deg,#7C5CFF,#FF8FC0);color:#fff;font-weight:900;font-size:1.4rem;overflow:hidden}
.cards .th img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;object-position:50% 20%}
.cards .tx{display:block;padding:.35rem .5rem .5rem}
.cards .tx b{display:block;font-size:.86rem;letter-spacing:-.02em;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.cards .tx span{font-size:.72rem;color:var(--mute);display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
table{width:100%;border-collapse:collapse;font-size:.88rem}
th,td{text-align:left;padding:.42rem .3rem;border-bottom:1px solid var(--line)}
th{color:var(--mute);font-size:.76rem}
td.n{font-weight:800}
td a{font-weight:800}
.faq dt{font-weight:900;margin:.6rem 0 .1rem;font-size:.92rem}
.faq dd{margin:0;color:#4A4566;font-size:.9rem}
.ladder{display:flex;flex-direction:column;gap:.4rem;margin:0;padding:0;list-style:none}
.ladder li{display:grid;grid-template-columns:4.2rem 1fr auto;gap:.6rem;align-items:center;border-top:1px dashed var(--line);padding:.4rem 0;font-size:.9rem}
.ladder li:first-child{border-top:0}
.ladder .y{font-weight:900;color:var(--main)}
.ladder .nm{font-weight:800}
.ladder .sub{color:var(--mute);font-size:.78rem}
.note{color:var(--mute);font-size:.78rem;line-height:1.6}
.ladder li.me{background:#F3EFFF;border-radius:.6rem;margin:0 -.5rem;padding:.4rem .5rem;border-top-color:transparent}
.credit{font-size:.7rem;color:var(--mute);margin:.45rem 0 0;line-height:1.5;word-break:break-all}
.credit a{color:var(--mute);text-decoration:underline}
.facts{display:grid;grid-template-columns:repeat(auto-fill,minmax(10rem,1fr));gap:.5rem;margin:0;padding:0;list-style:none}
.facts li{background:#FBFAFF;border:1px solid var(--line);border-radius:.8rem;padding:.55rem .7rem}
.facts li span{display:block;color:var(--mute);font-size:.74rem;font-weight:700}
.facts li b{font-size:.95rem}
.prose p{margin:.2rem 0 .5rem;font-size:.92rem;color:#3A3558}
.cta{background:linear-gradient(135deg,#6C4DFF,#A24DFF);color:#fff;border-radius:1rem;padding:1rem;margin:1rem 0;text-align:center}
.cta b{display:block;font-size:1.05rem;margin-bottom:.2rem}
.cta p{margin:0 0 .7rem;font-size:.86rem;opacity:.9}
.cta a{background:#fff;color:#5B3BE8!important;border-radius:999px;padding:.55rem 1.1rem;font-weight:900;font-size:.9rem;display:inline-block;text-decoration:none!important}
footer{color:var(--mute);font-size:.78rem;padding:2rem 0 3rem;text-align:center;line-height:1.8}
footer a{color:var(--mute);text-decoration:underline}
@media(max-width:520px){h1{font-size:1.32rem}.hero .ph{width:5.4rem;height:6.8rem}section{padding:.8rem}}
"""


GA_SNIPPET = '''<script async src="https://www.googletagmanager.com/gtag/js?id=G-CG015HK9MG"></script>
<script>window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments);}gtag('js',new Date());gtag('config','G-CG015HK9MG');</script>'''


def page(title, desc, canonical, ogtitle, ogimage, ogtype, body, jsonld, ogdim='', robots='', extra_head=''):
    return f"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{esc(canonical)}">{chr(10) + '<meta name="robots" content="' + robots + '">' if robots else ''}
<meta property="og:type" content="{ogtype}">
<meta property="og:site_name" content="나이스타">
<meta property="og:title" content="{esc(ogtitle)}">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:image" content="{esc(ogimage)}">
{ogdim}
<meta property="og:url" content="{esc(canonical)}">
<meta property="og:locale" content="ko_KR">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{esc(ogtitle)}">
<meta name="twitter:description" content="{esc(desc)}">
<meta name="twitter:image" content="{esc(ogimage)}">
<link rel="icon" type="image/png" href="/favicon.png">
<link rel="apple-touch-icon" href="/icon-192.png">
<link rel="stylesheet" href="/assets/seo.css?v=20261207">{extra_head}
<script type="application/ld+json">{jsonld}</script>
{GA_SNIPPET}
</head>
<body>
<header class="top"><div class="wrap"><b>🌟 나이스타</b><a class="open" href="https://naistar.kr/">앱 열기</a></div></header>
<main class="wrap">
{body}
</main>
<footer class="wrap">
<p>나이스타는 연예인·아이돌·프로야구 선수의 나이를 비교하고 동갑 스타를 찾는 무료 웹 앱입니다.</p>
<p>인물 정보는 Wikidata, 사진은 Wikimedia Commons, 야구 기록·사진은 KBO 공식 홈페이지(koreabaseball.com) 자료를 이용합니다. 재미로 보는 앱이며 공식 자료가 아닙니다.</p>
<p><a href="https://naistar.kr/">나이스타 홈</a> · <a href="https://naistar.kr/about.html">서비스 소개</a> · <a href="https://naistar.kr/privacy.html">개인정보 처리방침</a> · 문의 hello@aitestu.com</p>
<p>© 2026 나이스타 · 운영 워니메이커스</p>
</footer>
</body>
</html>
"""


def hero_block(e, age):
    ph = photo_url(e, 320)
    thumb = (f'<img src="{esc(ph)}" alt="{esc(e["name"])} 사진" loading="lazy" referrerpolicy="no-referrer" '
             f'onerror="this.parentNode.textContent=\'{esc(e["name"][:1])}\'">') if ph else esc(e['name'][:1])
    rows = [('출생', birth_text(e['birth']) if e.get('prec', 1) else e['birth'][:4] + '년')]
    if e.get('death'):
        rows.append(('사망', birth_text(e['death'])))
    rows.append(('나이', ('향년 ' if e.get('death') else '만 ') + f'{age}세'))
    if e['kind'] == 'bb':
        rows.append(('소속', e['team'][1]))
        rows.append(('포지션', (e.get('pos') or '') + (f" · No.{e['no']}" if e.get('no') else '')))
    else:
        if e.get('group'):
            rows.append(('그룹', e['group'][0]))
        if e.get('role'):
            rows.append(('직업', e['role']))
    dl = ''.join(f'<dt>{esc(k)}</dt><dd>{esc(v)}</dd>' for k, v in rows if v)
    return f"""<div class="hero"><div class="ph">{thumb}</div><div class="info">
<b>{esc(e['name'])}</b>{('<div class="r">' + esc(e.get('en')) + '</div>') if e.get('en') and e.get('en') != e['name'] else ''}
<dl>{dl}</dl>
<p style="margin:.8rem 0 0"><a class="btn" href="https://naistar.kr/?star={quote(e['id'])}">{esc(e['name'])} 상세·응원하기 →</a></p>
</div></div>{photo_credit(e)}"""


def photo_credit(e):
    """사진 출처 표시(위키미디어 공용 사진은 저작자·라이선스 표기가 이용 조건)."""
    if e.get('img'):
        page_url = 'https://commons.wikimedia.org/wiki/File:' + quote(e['img'].replace(' ', '_'))
        who = ' · '.join(x for x in (e.get('au'), e.get('lic')) if x)
        return (f'<p class="credit">사진: {esc(who) + " · " if who else ""}'
                f'<a href="{esc(page_url)}" rel="nofollow noopener" target="_blank">Wikimedia Commons</a></p>')
    if photo_url(e):
        return '<p class="credit">사진: KBO 공식 홈페이지(koreabaseball.com)</p>'
    return ''


def same_age_cards(lst, limit=6):
    out = []
    for s in lst[:limit]:
        ph = photo_url(s, 320)
        th = (f'<img src="{esc(ph)}" alt="{esc(s["name"])}" loading="lazy" referrerpolicy="no-referrer" '
              f'onerror="this.parentNode.textContent=\'{esc(s["name"][:1])}\'">') if ph else esc(s['name'][:1])
        sub = s['role'] or (s['group'][0] if s.get('group') else '') or ('아이돌' if s['kind'] == 'idol' else '')
        out.append(f'<li><a href="/star/{esc(s["id"])}/"><span class="th">{th}</span>'
                   f'<span class="tx"><b>{esc(s["name"])}</b><span>{esc(sub)}</span></span></a></li>')
    return '<ul class="cards">' + ''.join(out) + '</ul>'


def faq_html(items):
    return '<dl class="faq">' + ''.join(f'<dt>{esc(q)}</dt><dd>{esc(a)}</dd>' for q, a in items) + '</dl>'


def jsonld_faq(items):
    return {
        '@context': 'https://schema.org', '@type': 'FAQPage',
        'mainEntity': [{'@type': 'Question', 'name': q,
                        'acceptedAnswer': {'@type': 'Answer', 'text': a}} for q, a in items],
    }


PAGE_HASH = {}


def write(path, text):
    PAGE_HASH[path.replace(os.sep, '/')] = hashlib.sha1(text.encode('utf-8')).hexdigest()[:16]
    full = os.path.join(ROOT, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, 'w', encoding='utf-8') as f:
        f.write(text)


# ── OG images ──────────────────────────────────────────────────────────────
def font(sz):
    return ImageFont.truetype(FONT, sz)


def hex_rgb(h):
    h = h.lstrip('#')
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


_FONTS = {}


def cfont(sz):
    if sz not in _FONTS:
        _FONTS[sz] = ImageFont.truetype(FONT, sz)
    return _FONTS[sz]


def draw_og(path, title, sub, foot, color=(75, 43, 214)):
    W, H = 1200, 630
    r0, g0, b0 = color
    r1, g1, b1 = 255, 95, 162
    grad = Image.new('RGB', (1, H))
    px = grad.load()
    for y in range(H):
        t = y / H
        px[0, y] = (int(r0 + (r1 - r0) * t), int(g0 + (g1 - g0) * t), int(b0 + (b1 - b0) * t))
    im = grad.resize((W, H)).convert('RGBA')
    ov = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    d2 = ImageDraw.Draw(ov)
    d2.ellipse([1050 - 240, -60 - 240, 1050 + 240, -60 + 240], fill=(255, 255, 255, 30))
    d2.ellipse([60 - 200, 660 - 200, 60 + 200, 660 + 200], fill=(255, 255, 255, 24))
    im = Image.alpha_composite(im, ov).convert('RGB')
    d = ImageDraw.Draw(im)
    d.text((56, 40), '나이스타', font=cfont(34), fill=(255, 255, 255))
    size = 82
    while size > 44 and d.textlength(title, font=cfont(size)) > W - 120:
        size -= 4
    d.text((56, 222), title, font=cfont(size), fill=(255, 255, 255))
    d.text((56, 222 + size + 28), sub[:60], font=cfont(36), fill=(255, 255, 255))
    d.text((56, 556), foot, font=cfont(28), fill=(255, 255, 255))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    im.save(path, quality=90, optimize=True)


# ── 생일(월·일) 페이지 ────────────────────────────────────────────────────────
MONTH_KO = ['1월', '2월', '3월', '4월', '5월', '6월', '7월', '8월', '9월', '10월', '11월', '12월']
MONTH_DAYS = [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]  # 윤년 기준(02-29 포함)

SIGN_RANGE = {name: (s, e) for s, e, name in [
    ((12, 22), (1, 19), '염소자리'), ((1, 20), (2, 18), '물병자리'), ((2, 19), (3, 20), '물고기자리'),
    ((3, 21), (4, 19), '양자리'), ((4, 20), (5, 20), '황소자리'), ((5, 21), (6, 21), '쌍둥이자리'),
    ((6, 22), (7, 22), '게자리'), ((7, 23), (8, 22), '사자자리'), ((8, 23), (9, 22), '처녀자리'),
    ((9, 23), (10, 22), '천칭자리'), ((10, 23), (11, 22), '전갈자리'), ((11, 23), (12, 21), '사수자리')]}

# 생일 페이지에서만 쓰는 스타일(다른 페이지 출력이 바뀌지 않도록 head 에 따로 넣는다).
BIRTH_STYLE = """
<style>
.days{display:grid;grid-template-columns:repeat(auto-fill,minmax(2.9rem,1fr));gap:.35rem;margin:.2rem 0 0;padding:0;list-style:none}
.days li a,.days li span{display:block;text-align:center;border:1px solid var(--line);border-radius:.5rem;padding:.34rem .1rem;font-size:.82rem;font-weight:800;background:#FBFAFF;color:var(--ink)}
.days li a:hover{background:#F0EBFF;text-decoration:none}
.days li.me span{background:linear-gradient(135deg,#6C4DFF,#A24DFF);color:#fff;border-color:transparent}
.pager{display:flex;justify-content:space-between;gap:.6rem;margin:.9rem 0 .1rem;font-size:.88rem;font-weight:800}
</style>"""

BIRTH_ORDER = [f'{m:02d}-{d:02d}' for m in range(1, 13) for d in range(1, MONTH_DAYS[m - 1] + 1)]


def md_label(md):
    return f'{int(md[:2])}월 {int(md[3:])}일'


def age_txt(s):
    a = age_now(s['birth'], s.get('death'))
    return ('향년 ' if s.get('death') else '만 ') + f'{a}세'


def side_of(s):
    """직업·소속 한 줄 표기."""
    return s['role'] or (s['group'][0] if s.get('group') else '') or ('아이돌' if s['kind'] == 'idol' else '')


def build_birth_pages(by_mmdd, urls):
    """생일별 페이지 /birth/MM-DD/ 366개와 모아 보기 /birth/ 를 만든다.
    각 날짜 페이지에는 그날 태어난 스타의 사진 카드·전체 목록·분야별 목록·FAQ·
    이전/다음 날 이동을 넣고, 별자리·출생연도 범위를 요약한다."""
    counts = {}
    for md in BIRTH_ORDER:
        m, d = int(md[:2]), int(md[3:])
        lbl = md_label(md)
        lst = sorted(by_mmdd.get(md, []), key=rank_key)
        n = len(lst)
        counts[md] = n
        years = sorted({int(s['birth'][:4]) for s in lst})
        sign = star_sign(m, d)
        sg, eg = SIGN_RANGE.get(sign, ((0, 0), (0, 0)))
        oldest, youngest = min(lst, key=lambda s: s['birth']), max(lst, key=lambda s: s['birth'])
        top = ', '.join(display_name(s) for s in lst[:6])

        if n:
            lead = (f'{lbl}에 태어난 스타 <b>{n}명</b>을 나이스타에서 모았습니다. '
                    f'가장 나이가 많은 {esc(display_name(oldest))}({int(oldest["birth"][:4])}년생)부터 '
                    f'가장 어린 {esc(display_name(youngest))}({int(youngest["birth"][:4])}년생)까지, '
                    f'출생연도와 나이를 한눈에 볼 수 있습니다.')
        else:
            lead = f'{lbl}에 태어난 스타는 아직 나이스타에 등록되어 있지 않습니다.'
        if md == '02-29':
            lead += ' 2월 29일은 윤년에만 있는 날입니다.'

        facts = []
        if n:
            facts = [('태어난 스타', f'{n}명'), ('별자리', sign), ('출생연도', f'{years[0]}~{years[-1]}년생')]
            cats = {}
            for s in lst:
                cats.setdefault(label_of(s) or '스타', []).append(s)
            for name, mem in sorted(cats.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:2]:
                facts.append((name, f'{len(mem)}명'))
        facts_html = '<ul class="facts">' + ''.join(
            f'<li><span>{esc(k)}</span><b>{esc(v)}</b></li>' for k, v in facts) + '</ul>' if facts else ''

        cat_secs = []
        if n:
            cats = {}
            for s in lst:
                cats.setdefault(label_of(s) or '스타', []).append(s)
            for name, mem in sorted(cats.items(), key=lambda kv: (-len(kv[1]), kv[0])):
                names = ', '.join(display_name(s) for s in mem[:8])
                tail = f' 등 {len(mem)}명' if len(mem) > 8 else f' {len(mem)}명'
                lead_m = min(mem, key=lambda s: s['birth'])
                if len(mem) == 1:
                    cat_txt = (f'{esc(lbl)}에 태어난 {esc(name)}{josa(name, ("은", "는"))} '
                               f'{esc(display_name(lead_m))} 1명입니다. 나이·생일·동갑 스타는 '
                               f'<a href="/star/{esc(slug_of(lead_m["id"]))}/">상세 페이지</a>에서 볼 수 있습니다.')
                else:
                    cat_txt = (f'{esc(lbl)}에 태어난 {esc(name)}{josa(name, ("은", "는"))} {esc(names)}{esc(tail)}입니다. '
                               f'이 가운데 가장 나이가 많은 {esc(display_name(lead_m))}의 나이·생일·동갑 스타는 '
                               f'<a href="/star/{esc(slug_of(lead_m["id"]))}/">상세 페이지</a>에서 볼 수 있습니다.')
                cat_secs.append(
                    f'<h2>{esc(lbl)}생 {esc(name)}</h2><div class="prose"><p>{cat_txt}</p></div>')

        faqs = []
        if n:
            faqs.append((f'{lbl}에 태어난 연예인·스타는 누구인가요?',
                         f'{top}' + (f' 등 {n}명' if n > 6 else f' {n}명') + '입니다. '
                         f'나이스타에는 아이돌·배우·가수·프로야구 선수를 함께 등록하고 있습니다.'))
            idols = [s for s in lst if s['kind'] == 'idol' or s.get('group')]
            if idols:
                inames = ', '.join(display_name(s) for s in idols[:8])
                faqs.append((f'{lbl}생 아이돌은 누구인가요?',
                             f'{inames}' + (f' 등 {len(idols)}명' if len(idols) > 8 else f' {len(idols)}명') + '입니다.'))
            faqs.append((f'{lbl}은 무슨 별자리인가요?',
                         f'{sign}입니다({sg[0]}월 {sg[1]}일~{eg[0]}월 {eg[1]}일). ' +
                         (f'{lbl}은 {sign} 구간에 들어갑니다.' if md != '02-29' else '2월 29일도 물고기자리입니다.')))
            faqs.append((f'{lbl}생 스타 중 가장 나이가 많은 사람은?',
                         f'{display_name(oldest)}({birth_text(oldest["birth"])}, {age_txt(oldest)})입니다.'))
            faqs.append((f'{lbl}생 스타 중 가장 어린 사람은?',
                         f'{display_name(youngest)}({birth_text(youngest["birth"])}, {age_txt(youngest)})입니다.'))
        if md == '02-29':
            faqs.append(('2월 29일생은 해마다 생일이 있나요?',
                         '2월 29일은 윤년에만 있는 날이라 4년에 한 번 돌아옵니다. 평년에는 3월 1일에 생일을 챙기는 경우가 많습니다.'))

        i = BIRTH_ORDER.index(md)
        prev_md, next_md = BIRTH_ORDER[i - 1], BIRTH_ORDER[(i + 1) % len(BIRTH_ORDER)]
        days_html = '<ul class="days">' + ''.join(
            (f'<li class="me"><span>{d2}일</span></li>' if d2 == d else
             f'<li><a href="/birth/{m:02d}-{d2:02d}/">{d2}일</a></li>')
            for d2 in range(1, MONTH_DAYS[m - 1] + 1)) + '</ul>'

        cards = same_age_cards(lst, 24) if n else ''
        rows = ''.join(
            f'<tr><td class="n"><a href="/star/{esc(slug_of(s["id"]))}/">{esc(display_name(s))}</a></td>'
            f'<td>{esc(side_of(s))}</td><td>{esc(birth_text(s["birth"]))}</td><td>{esc(age_txt(s))}</td></tr>'
            for s in lst)
        crumb = (f'<a href="/">나이스타</a> › <a href="/birth/">생일별 스타</a> › '
                 f'<a href="/birth/#m{m}">{m}월</a> › {esc(lbl)}')
        body = f"""<nav class="crumb">{crumb}</nav>
<h1>{esc(lbl)} 태어난 스타</h1>
<p class="lead">{lead}</p>
{facts_html}
{('<section><h2>' + esc(lbl) + '생 스타 ' + (str(n) + '명') + '</h2>' + cards + (f'<p class="note" style="margin:.7rem 0 0">전체 {n}명 중 24명을 사진으로 보여 줍니다. 아래 목록에서 전원을 확인하세요.</p>' if n > 24 else '') + '</section>') if n else ''}
{('<section><h2>' + esc(lbl) + ' 태어난 스타 전체 목록</h2><table><thead><tr><th>이름</th><th>직업·소속</th><th>생일</th><th>나이</th></tr></thead><tbody>' + rows + '</tbody></table></section>') if n else ''}
{(('<section>' + chr(10).join(cat_secs) + '</section>') if cat_secs else '')}
<section>
<h2>{esc(lbl)} 자주 묻는 질문</h2>
{faq_html(faqs)}
</section>
<div class="cta"><b>내 생일로 동갑 스타 찾기</b><p>나이스타는 5,000명이 넘는 스타의 나이를 비교하고, 하루 한 번 하트로 응원할 수 있어요.</p><a href="https://naistar.kr/">나이스타에서 열기 →</a></div>
<section>
<h2>{m}월의 다른 생일</h2>
{days_html}
<div class="pager"><a href="/birth/{prev_md}/">← {md_label(prev_md)}</a><a href="/birth/{next_md}/">{md_label(next_md)} →</a></div>
</section>
"""
        title = f'{lbl} 태어난 스타 {n}명 ({lbl}생 연예인·아이돌) | 나이스타'
        desc = (f'{lbl}에 태어난 스타 {n}명. {top}'
                + (f' 등' if n > 6 else '') + f'. {years[0]}~{years[-1]}년생, {sign}. '
                '출생연도와 나이를 정리했습니다. 나이스타에서 같은 생일 스타를 찾아보세요.')
        if len(desc) > 155:
            desc = desc[:152] + '…'
        url = f'{SITE}/birth/{md}/'
        og = og_url('birth', md)
        graph = [{'@type': 'CollectionPage', '@id': url + '#page', 'name': f'{lbl} 태어난 스타',
                  'url': url, 'inLanguage': 'ko', 'isPartOf': {'@id': SITE + '/#website'}}]
        if lst:
            graph.append({'@type': 'ItemList', 'name': f'{lbl} 태어난 스타', 'numberOfItems': n,
                          'itemListElement': [
                              {'@type': 'ListItem', 'position': k,
                               'url': f'{SITE}/star/{slug_of(s["id"])}/', 'name': s['name']}
                              for k, s in enumerate(lst[:40], 1)]})
        graph.append({'@type': 'BreadcrumbList', 'itemListElement': [
            {'@type': 'ListItem', 'position': 1, 'name': '나이스타', 'item': SITE + '/'},
            {'@type': 'ListItem', 'position': 2, 'name': '생일별 스타', 'item': SITE + '/birth/'},
            {'@type': 'ListItem', 'position': 3, 'name': lbl, 'item': url}]})
        if faqs:
            faq = jsonld_faq(faqs)
            faq.pop('@context')
            graph.append(faq)
        write(f'birth/{md}/index.html',
              page(title, desc, url, f'{lbl} 태어난 스타 {n}명 · {sign}', og, 'website', body,
                   json.dumps({'@context': 'https://schema.org', '@graph': graph}, ensure_ascii=False),
                   '<meta property="og:image:width" content="1200">\n<meta property="og:image:height" content="630">',
                   '', BIRTH_STYLE))
        urls.append((f'/birth/{md}/', '0.6', 'weekly'))

    # --- 생일 모아 보기(/birth/)
    total = sum(counts.values())
    months = []
    for m in range(1, 13):
        items = ''.join(
            f'<li><span class="y">{d}일</span><span><a class="nm" href="/birth/{m:02d}-{d:02d}/">'
            f'{m}월 {d}일 태어난 스타</a></span><span class="sub">{counts.get(f"{m:02d}-{d:02d}", 0)}명</span></li>'
            for d in range(1, MONTH_DAYS[m - 1] + 1))
        months.append(f'<section id="m{m}"><h2>{m}월 태어난 스타</h2>'
                      f'<p class="note" style="margin:0 0 .5rem">{m}월생 스타 {sum(counts.get(f"{m:02d}-{d:02d}", 0) for d in range(1, MONTH_DAYS[m - 1] + 1))}명</p>'
                      f'<ul class="ladder">{items}</ul></section>')
    body = f"""<nav class="crumb"><a href="/">나이스타</a> › 생일별 스타</nav>
<h1>생일별 스타 찾기</h1>
<p class="lead">1월 1일부터 12월 31일까지, 366일 각 날짜에 태어난 스타를 모았습니다. 생일이 같은 연예인·아이돌·프로야구 선수를 찾고 나이와 출생연도를 비교해 보세요. 나이스타에 등록된 스타 {total}명의 생일이 모두 들어 있습니다.</p>
{chr(10).join(months)}
<div class="cta"><b>내 생일과 같은 날 태어난 스타는?</b><p>나이스타 앱에서 내 출생연도를 고르면 동갑 스타가 카드로 표시됩니다.</p><a href="https://naistar.kr/">나이스타에서 열기 →</a></div>
"""
    hub_faqs = [('태어난 날짜로 스타를 찾을 수 있나요?', '네. 위 목록에서 날짜를 누르면 그날 태어난 스타의 이름·직업·나이를 볼 수 있습니다.'),
                ('같은 생일 스타는 몇 명인가요?', f'날짜마다 다르며, 나이스타에는 366일 모두 스타가 등록되어 있습니다(총 {total}명).')]
    title = f'생일별 스타 — 366일 태어난 연예인·아이돌·야구선수 | 나이스타'
    desc = (f'1월 1일~12월 31일 날짜별로 태어난 스타를 정리했습니다. 생일이 같은 아이돌·배우·가수·프로야구 선수의 '
            f'나이와 출생연도를 한눈에 보고 동갑 스타를 찾아보세요(총 {total}명).')
    url = f'{SITE}/birth/'
    graph = [{'@type': 'CollectionPage', '@id': url + '#page', 'name': '생일별 스타 찾기', 'url': url,
              'inLanguage': 'ko', 'isPartOf': {'@id': SITE + '/#website'},
              'hasPart': [{'@type': 'WebPage', 'name': f'{m}월 태어난 스타', 'url': f'{url}#m{m}'} for m in range(1, 13)]},
             {'@type': 'BreadcrumbList', 'itemListElement': [
                 {'@type': 'ListItem', 'position': 1, 'name': '나이스타', 'item': SITE + '/'},
                 {'@type': 'ListItem', 'position': 2, 'name': '생일별 스타', 'item': url}]},
             jsonld_faq(hub_faqs)]
    graph[-1].pop('@context')
    write('birth/index.html',
          page(title, desc, url, '생일별 스타 — 366일 태어난 스타', og_url('birth', 'default'), 'website', body,
               json.dumps({'@context': 'https://schema.org', '@graph': graph}, ensure_ascii=False),
               '<meta property="og:image:width" content="1200">\n<meta property="og:image:height" content="630">',
               '', BIRTH_STYLE))
    urls.append(('/birth/', '0.7', 'weekly'))
    return counts


# ── build pages ────────────────────────────────────────────────────────────
def build(mode='all'):
    stars, by_year, groups, teams = load()
    # 기존 파일은 덮어쓴다(디렉터리 삭제는 파일 수가 많아 매우 느리므로 하지 않는다).
    # 구조가 바뀌어 없어진 페이지만 지우려면 tools/prune_static_pages.py 참고.

    write('assets/seo.css', CSS.strip() + '\n')
    urls = [('/', '1.0', 'daily'), ('/about.html', '0.4', 'monthly'), ('/privacy.html', '0.3', 'yearly')]
    total = len(stars)
    print(f'엔티티 {total}명 · 연도 {len(by_year)} · 그룹 {len(groups)} · 구단 {len(teams)}')

    # --- star pages
    group_members = {g['id']: sorted(g['members'], key=lambda m: m['birth']) for g in groups}
    team_members = {}
    for s in stars.values():
        if s['kind'] == 'bb':
            team_members.setdefault(s['team'][0], []).append(s)
    for lst in team_members.values():
        lst.sort(key=lambda s: s['birth'])
    by_mmdd, by_label, by_name = {}, {}, {}
    for s in stars.values():
        if s.get('prec', 1):
            by_mmdd.setdefault(s['birth'][5:], []).append(s)
        lb = label_of(s)
        if lb:
            by_label.setdefault(lb, []).append(s)
        by_name.setdefault(s['name'], []).append(s)
    n_index = 0
    ME = ' class="me"'

    for e in stars.values():
        age = age_now(e['birth'], e.get('death'))
        if age is None:
            continue
        y = int(e['birth'][:4])
        prec = e.get('prec', 1)
        bt = birth_text(e['birth']) if prec else f'{y}년'
        a_txt = ('향년 ' if e.get('death') else '만 ') + f'{age}세'
        same_all = [s for s in by_year.get(y, []) if s['id'] != e['id'] and s['name'] != e['name']]
        same_all.sort(key=rank_key)
        same = same_all[:8]
        same_count = len(same_all)
        role = e['role'] or (e['group'][0] if e.get('group') else '')
        dname = display_name(e)
        eun = josa(dname, ('은', '는'))
        # 소개 문장: 소속·직업을 아는 경우에만 붙인다(모르면 "스타입니다." 같은 빈 문장을 넣지 않음).
        if e['kind'] == 'bb':
            kind_sent = f'{e["team"][1]} 소속 프로야구 선수입니다.'
        elif e.get('group'):
            kind_sent = f'{e["group"][0]} 멤버입니다.'
        elif e.get('role'):
            kind_sent = f'직업은 {e["role"]}입니다.'
        else:
            kind_sent = ''
        if prec:
            lead = pick(LEADS, e['id']).format(n=dname, eun=eun, b=bt, y=y, md=mmdd(e['birth']), a=a_txt)
        else:
            lead = f'{dname}{eun} {y}년생으로 {a_txt}(출생연도 기준 추정)입니다.'
        if kind_sent:
            lead += ' ' + kind_sent

        # 한눈에 보기(띠·별자리·다음 생일·나이)
        facts = [('나이', a_txt), ('출생', bt), ('띠', f'{tti(y)}띠')]
        faqs = [
            (f'{e["name"]} 나이는?',
             (f'향년 {age}세입니다. {bt}생, {birth_text(e["death"])} 별세.' if e.get('death') else
              f'만 {age}세입니다({TODAY.year}년 {TODAY.month}월 기준). {bt}생입니다.')),
        ]
        if prec:
            sign = star_sign(int(e['birth'][5:7]), int(e['birth'][8:10]))
            facts.append(('별자리', sign))
            faqs.append((f'{e["name"]} 생일은?', f'{mmdd(e["birth"])}입니다.'))
            if not e.get('death'):
                nd, nth = next_birthday(e['birth'])
                if nd:
                    facts.append(('다음 생일', f'{nd.year}.{nd.month:02d}.{nd.day:02d} ({nth}번째)'))
            faqs.append((f'{e["name"]} 별자리와 띠는?', f'{sign}이며, {y}년생이라 {tti(y)}띠입니다.'))
        else:
            faqs.append((f'{e["name"]} 띠는?', f'{y}년생이라 {tti(y)}띠입니다(양력 출생연도 기준).'))
        faqs.append((f'{e["name"]}{josa(e["name"], ("과", "와"))} 동갑인 스타는?',
                     (', '.join(s['name'] for s in same_all[:5]) or '아직 없습니다.') +
                     f' 등 {y}년생 스타를 나이스타에서 볼 수 있습니다.'))
        if e['kind'] == 'bb':
            faqs.append((f'{e["name"]} 소속팀은?', f'{e["team"][1]}입니다.' +
                         (f' 포지션은 {e["pos"]}입니다.' if e.get('pos') else '')))
        facts_html = '<ul class="facts">' + ''.join(
            f'<li><span>{esc(k)}</span><b>{esc(v)}</b></li>' for k, v in facts if v) + '</ul>'

        sections = []
        # 그룹 안에서의 나이 순서
        gid = e['group'][1] if e.get('group') else None
        mem = group_members.get(gid) or []
        if e['kind'] != 'bb' and len(mem) >= 2 and any(m['id'] == e['id'] for m in mem):
            k = next(i for i, m in enumerate(mem) if m['id'] == e['id']) + 1
            gname = e['group'][0]
            oldest, youngest = mem[0], mem[-1]
            pos_txt = ('맏이' if k == 1 else '막내' if k == len(mem) else f'{k}번째로 나이가 많은 멤버')
            gtxt = f'{dname}{eun} {gname} 멤버 {len(mem)}명 중 {pos_txt}입니다.'
            d_old = int(e['birth'][:4]) - int(oldest['birth'][:4])
            d_young = int(youngest['birth'][:4]) - y
            if k == 1:
                gtxt += f' 막내 {youngest["name"]}{josa(youngest["name"], ("과", "와"))} {d_young}살 차이입니다.'
            elif k == len(mem):
                gtxt += f' 맏이 {oldest["name"]}보다 {d_old}살 어립니다.'
            else:
                gtxt += f' 맏이 {oldest["name"]}보다 {d_old}살 어리고, 막내 {youngest["name"]}보다 {d_young}살 많습니다.'
            lad = ''.join(
                f'<li{ME if m["id"] == e["id"] else ""}><span class="y">{m["birth"][:4]}</span>'
                f'<span><a class="nm" href="/star/{esc(slug_of(m["id"]))}/">{esc(display_name(m))}</a> '
                f'<span class="sub">{esc(birth_text(m["birth"]))}</span></span><span class="sub">{i}번째</span></li>'
                for i, m in enumerate(mem, 1))
            sections.append(f"""<section>
<h2>{esc(gname)} 멤버 나이 순서</h2>
<div class="prose"><p>{esc(gtxt)}</p></div>
<ul class="ladder">{lad}</ul>
<p class="note" style="margin:.7rem 0 0"><a href="/group/{esc(slug_of(gid))}/">{esc(gname)} 멤버 나이 순서 전체 보기 →</a></p>
</section>""")
            faqs.append((f'{gname}에서 {e["name"]}{josa(e["name"], ("은", "는"))} 몇 번째로 나이가 많나요?',
                         f'멤버 {len(mem)}명 중 ' + ('맏이' if k == 1 else '막내' if k == len(mem) else f'{k}번째') + '입니다.'))

        # 구단 안에서의 나이 순서(야구)
        if e['kind'] == 'bb':
            tl = team_members.get(e['team'][0]) or []
            if len(tl) >= 2:
                k = next(i for i, s in enumerate(tl) if s['id'] == e['id']) + 1
                avg = sum(age_now(s['birth']) for s in tl) / len(tl)
                diff = age - avg
                ttxt = (f'{dname}{eun} {e["team"][1]} 선수 {len(tl)}명 중 나이가 {k}번째로 많습니다. '
                        f'구단 평균 나이(만 {avg:.1f}세)보다 {abs(diff):.1f}살 {"많" if diff >= 0 else "적"}습니다.')
                near = [s for s in tl if s['id'] != e['id'] and abs(int(s['birth'][:4]) - y) <= 1][:8]
                sections.append(f"""<section>
<h2>{esc(e['team'][1])}에서의 나이</h2>
<div class="prose"><p>{esc(ttxt)}</p></div>
{('<h2 style="margin-top:.8rem">나이가 비슷한 팀 동료</h2>' + same_age_cards(near, 8)) if near else ''}
<p class="note" style="margin:.7rem 0 0"><a href="/team/{esc(e['team'][0])}/">{esc(e['team'][1])} 선수 나이 순위 전체 보기 →</a></p>
</section>""")

        # 같은 생일 스타
        if prec:
            bd = sorted([s for s in by_mmdd.get(e['birth'][5:], []) if s['id'] != e['id']], key=rank_key)
            if bd:
                sections.append(f"""<section>
<h2>{esc(mmdd(e['birth']))}에 태어난 스타</h2>
<div class="prose"><p>{esc(dname)}{josa(dname, ('과', '와'))} 생일이 같은 스타는 나이스타에 {len(bd)}명 있습니다.</p></div>
{same_age_cards(bd, 8)}
</section>""")

        # 같은 이름의 다른 스타(동명이인) — 검색에서 엉뚱한 인물 페이지로 들어온 경우를 안내하고,
        # 인물 페이지끼리 연결해 검색엔진이 더 유명한 쪽을 고를 수 있게 한다.
        others = sorted([s for s in by_name.get(e['name'], []) if s['id'] != e['id']], key=lambda s: s['birth'])
        if others:
            olis = ''.join(
                f'<li><span class="y">{s["birth"][:4]}</span>'
                f'<span><a class="nm" href="/star/{esc(s["id"])}/">{esc(display_name(s))}</a> '
                f'<span class="sub">{esc(birth_text(s["birth"]) or str(int(s["birth"][:4])) + "년")} · '
                f'{esc(s.get("role") or (s["group"][0] if s.get("group") else ("아이돌" if s["kind"] == "idol" else "스타")))}</span></span>'
                f'<span class="sub">{esc(("향년 " if s.get("death") else "만 ") + str(age_now(s["birth"], s.get("death"))) + "세")}</span></li>'
                for s in others[:5])
            sections.append(f"""<section>
<h2>같은 이름의 다른 스타</h2>
<div class="prose"><p>'{esc(e['name'])}' 이름을 가진 스타가 나이스타에 {len(others) + 1}명 있습니다. 생년월일과 직업으로 구분해 보세요.</p></div>
<ul class="ladder">{olis}</ul>
</section>""")
            faqs.append((f'{e["name"]} 이름을 가진 다른 스타는?',
                         ', '.join(f'{display_name(s)}({birth_text(s["birth"]) or str(int(s["birth"][:4])) + "년생"})' for s in others[:4]) +
                         ' 등이 있습니다. 생년월일로 구분해 보세요.'))

        # 비슷한 나이의 같은 분야 스타(동갑 제외, 1살 위·아래)
        lb = label_of(e)
        if lb:
            near = [s for s in by_label.get(lb, []) if s['id'] != e['id'] and abs(int(s['birth'][:4]) - y) == 1
                    and not (gid and s.get('group') and s['group'][1] == gid)]
            near.sort(key=lambda s: (rank_key(s), s['birth']))
            if len(near) >= 3:
                sections.append(f"""<section>
<h2>{esc(dname)}{josa(dname, ('과', '와'))} 1살 차이 나는 {esc(lb)}</h2>
{same_age_cards(near, 8)}
</section>""")

        # 'OO 나이' 검색 의도는 제목 앞부분에서 바로 답하되, 12-15 개편처럼 '만 N세'를 넣지 않은 축약형.
        # 예: 안정환 나이 (축구 선수, 1976년생) | 나이스타 — 직업·연생이 없는 경우 빈 괄호·쉼표 없이 생략.
        role_tag = title_role(e)
        year_tag = f'{y}년생' if birth_parse(e.get('birth')) else ''
        paren_title = ', '.join(x for x in (role_tag, year_tag) if x)
        title = f'{dname} 나이' + (f' ({paren_title})' if paren_title else '') + ' | 나이스타'
        paren = ', '.join(x for x in (e.get('stage'), role) if x)
        desc = (f'{e["name"]}{"(" + paren + ")" if paren else ""}{josa(e["name"], ("은", "는"))} '
                f'{bt}생, {a_txt}입니다. {tti(y)}띠' + (f'·{star_sign(int(e["birth"][5:7]), int(e["birth"][8:10]))}' if prec else '') +
                f'. {y}년생 동갑 스타 {same_count}명과 나이·생일을 비교해 보세요.')
        if len(desc) > 155:
            desc = desc[:152] + '…'
        og = photo_url(e, 1200) if e.get('img') else f'{SITE}/og/star-default.png'
        crumbs = [('나이스타', '/'), (f'{y}년생', f'/year/{y}/')]
        if e['kind'] == 'bb':
            crumbs = [('나이스타', '/'), (e['team'][2], f'/team/{e["team"][0]}/')]
        elif e.get('group'):
            crumbs = [('나이스타', '/'), (e['group'][0], f'/group/{e["group"][1]}/')]
        crumb_html = ' › '.join(f'<a href="{u}">{esc(n)}</a>' for n, u in crumbs) + f' › {esc(e["name"])}'
        body = f"""<nav class="crumb">{crumb_html}</nav>
<h1>{esc(dname)} 나이·생일</h1>
<p class="lead">{esc(lead)}</p>
{hero_block(e, age)}
<section>
<h2>{esc(e['name'])} 한눈에 보기</h2>
{facts_html}
</section>
{chr(10).join(sections)}
<section>
<h2>같은 {y}년생 동갑 스타</h2>
{same_age_cards(same)}
<p class="note" style="margin:.7rem 0 0"><a href="/year/{y}/">{y}년생 스타 전체 보기 →</a></p>
</section>
<section>
<h2>{esc(e['name'])} 자주 묻는 질문</h2>
{faq_html(faqs)}
</section>
<div class="cta"><b>{esc(e['name'])}{josa(e['name'], ('을', '를'))} 응원해 보세요</b><p>나이스타에서 하트·한 줄 답글로 응원하면 실시간 인기 순위에 바로 반영돼요.</p><a href="https://naistar.kr/?star={quote(e['id'])}">나이스타에서 응원하기 →</a></div>
"""
        url = f'{SITE}/star/{slug_of(e["id"])}/'
        person = {'@type': 'Person', '@id': url + '#person', 'name': e['name'], 'url': url}
        alt = [x for x in (e.get('stage'), e.get('en')) if x and x != e['name']]
        if alt:
            person['alternateName'] = list(dict.fromkeys(alt))
        person['birthDate'] = e['birth'] if prec else str(y)
        if e.get('death'):
            person['deathDate'] = e['death'][:10]
        if photo_url(e):
            person['image'] = photo_url(e, 1200) if e.get('img') else photo_url(e)
        if e['kind'] == 'bb':
            person['jobTitle'] = '프로야구 선수'
            person['memberOf'] = {'@type': 'SportsTeam', 'name': e['team'][1]}
        else:
            if e.get('role'):
                person['jobTitle'] = e['role'].split(' · ')[0]
            if e.get('group'):
                person['memberOf'] = {'@type': 'MusicGroup', 'name': e['group'][0]}
        if re.fullmatch(r'Q\d+', e['id']):
            person['sameAs'] = [f'https://www.wikidata.org/wiki/{e["id"]}']
        bc = {'@type': 'BreadcrumbList', 'itemListElement': [
            {'@type': 'ListItem', 'position': i, 'name': n, 'item': SITE + u}
            for i, (n, u) in enumerate(crumbs + [(e['name'], url[len(SITE):])], 1)]}
        faq = jsonld_faq(faqs)
        faq.pop('@context')
        graph = {'@context': 'https://schema.org', '@graph': [person, bc, faq]}

        indexable = index_score(e) >= 4
        ogdim = '' if e.get('img') else '<meta property="og:image:width" content="1200">\n<meta property="og:image:height" content="630">'
        write(f'star/{slug_of(e["id"])}/index.html',
              page(title, desc, url, f'{dname} · {bt} · {a_txt}', og, 'profile', body,
                   json.dumps(graph, ensure_ascii=False), ogdim, '' if indexable else 'noindex,follow'))
        if indexable:
            n_index += 1
            urls.append((f'/star/{slug_of(e["id"])}/', '0.6', 'weekly'))
    print(f'스타 페이지 색인 대상 {n_index}개 / 전체 {len(stars)}개')

    # --- birth (month-day) pages
    birth_counts = build_birth_pages(by_mmdd, urls)
    print(f'생일 페이지 {len(birth_counts)}개 · 생일 스타 {sum(birth_counts.values())}명')

    # --- year pages
    for y in sorted(by_year):
        lst = sorted(by_year[y], key=rank_key)
        lo, hi = THIS_YEAR - y - 1, THIS_YEAR - y
        title = f'{y}년생 스타 나이·생일 ({len(lst)}명) | 나이스타'
        desc = (f'{y}년생은 {THIS_YEAR}년 기준 만 {lo}~{hi}세입니다. 나이스타에 등록된 {y}년생 스타 {len(lst)}명의 '
                f'이름·직업·생일을 한눈에 보고 동갑 스타를 찾아보세요.')
        og = og_url('year', y)
        rows = ''.join(
            f'<tr><td><a href="/star/{esc(s["id"])}/">{esc(s["name"])}</a></td>'
            f'<td>{esc(s["role"] or (s["group"][0] if s.get("group") else ""))}</td>'
            f'<td>{esc(birth_text(s["birth"]))}</td><td>만 {age_now(s["birth"], s.get("death"))}세</td></tr>'
            for s in lst[:300])
        faqs = [(f'{y}년생은 몇 살인가요?', f'{THIS_YEAR}년 기준 만 {lo}세 또는 만 {hi}세입니다(생일 전후로 다릅니다).'),
                (f'{y}년생 스타는 몇 명인가요?', f'나이스타에 {len(lst)}명이 등록되어 있습니다.'),
                ('동갑 스타는 어떻게 찾나요?', '나이스타 앱에서 내 출생연도를 고르면 같은 해에 태어난 스타가 카드로 표시됩니다.')]
        body = f"""<nav class="crumb"><a href="/">나이스타</a> › {y}년생</nav>
<h1>{y}년생 스타 나이</h1>
<p class="lead">{y}년생은 {THIS_YEAR}년 기준 <b>만 {lo}~{hi}세</b>입니다. 나이스타에 등록된 {y}년생 스타 {len(lst)}명을 생일과 직업과 함께 정리했습니다.</p>
{same_age_cards(lst, 12)}
<section>
<h2>{y}년생 스타 전체 목록</h2>
<table><thead><tr><th>이름</th><th>직업·소속</th><th>생일</th><th>나이</th></tr></thead><tbody>{rows}</tbody></table>
<p class="note" style="margin-top:.7rem">전체 {len(lst)}명 중 {'300' if len(lst) > 300 else len(lst)}명을 보여 줍니다.</p>
</section>
<section><h2>자주 묻는 질문</h2>{faq_html(faqs)}</section>
<div class="cta"><b>내 출생연도를 골라 동갑 스타를 찾아보세요</b><p>나이스타는 5,000명이 넘는 스타의 나이를 비교하고 하루 한 번 하트로 응원할 수 있어요.</p><a href="https://naistar.kr/?year={y}">나이스타에서 열기 →</a></div>
"""
        write(f'year/{y}/index.html',
              page(title, desc, f'{SITE}/year/{y}/', f'{y}년생 스타 {len(lst)}명 · 나이·생일', og, 'website', body,
                   json.dumps(jsonld_faq(faqs), ensure_ascii=False), '<meta property="og:image:width" content="1200">\n<meta property="og:image:height" content="630">'))
        urls.append((f'/year/{y}/', '0.7', 'weekly'))

    # --- team pages
    for t in teams:
        code, name, short = t['c'], t['n'], t['s']
        lst = sorted([s for s in stars.values() if s['kind'] == 'bb' and s['team'][0] == code],
                     key=lambda s: s['birth'])
        if not lst:
            continue
        ages = [age_now(s['birth']) for s in lst]
        avg = sum(ages) / len(ages)
        old, young = lst[0], lst[-1]
        title = f'{name} 선수 나이 순위 (평균 만 {avg:.1f}세) | 나이스타'
        desc = (f'{name} 소속 선수 {len(lst)}명의 나이를 정리했습니다. 평균 만 {avg:.1f}세, 최고참 {old["name"]}, '
                f'막내 {young["name"]}. 나이스타에서 구단 동갑 선수와 주간 응원 배틀을 확인하세요.')
        og = og_url('team', code)
        rows = ''.join(
            f'<tr><td><a href="/star/{esc(s["id"])}/">{esc(s["name"])}</a></td><td>{esc(s.get("pos") or "")}</td>'
            f'<td>{esc(s.get("no") or "")}</td><td>{esc(birth_text(s["birth"]))}</td><td>만 {age_now(s["birth"])}세</td></tr>'
            for s in lst)
        faqs = [(f'{name} 선수 평균 나이는?', f'만 {avg:.1f}세입니다(2026 시즌 등록 선수 {len(lst)}명 기준).'),
                (f'{name} 최고참은?', f'{old["name"]}({birth_text(old["birth"])})입니다.'),
                (f'{name} 막내는?', f'{young["name"]}({birth_text(young["birth"])})입니다.')]
        body = f"""<nav class="crumb"><a href="/">나이스타</a> › <a href="/?team={code}">KBO</a> › {esc(short)}</nav>
<h1>{esc(name)} 선수 나이 순위</h1>
<p class="lead">{esc(name)} 소속 {len(lst)}명의 나이를 정리했습니다. 평균 <b>만 {avg:.1f}세</b>, 최고참 {esc(old['name'])}, 막내 {esc(young['name'])}입니다.</p>
{same_age_cards(sorted(lst, key=rank_key), 6)}
<section>
<h2>{esc(name)} 선수 전체 나이</h2>
<table><thead><tr><th>이름</th><th>포지션</th><th>등번호</th><th>생일</th><th>나이</th></tr></thead><tbody>{rows}</tbody></table>
</section>
<section><h2>자주 묻는 질문</h2>{faq_html(faqs)}</section>
<div class="cta"><b>{esc(short)} 주간 응원 배틀에 참여하세요</b><p>KBO 10개 구단 중 우리 구단에 하루 한 표, 실시간 응원 점유율을 확인해 보세요.</p><a href="https://naistar.kr/?battle=1">응원 배틀 열기 →</a></div>
"""
        write(f'team/{code}/index.html',
              page(title, desc, f'{SITE}/team/{code}/', f'{name} 선수 나이 순위', og, 'website', body,
                   json.dumps(jsonld_faq(faqs), ensure_ascii=False), '<meta property="og:image:width" content="1200">\n<meta property="og:image:height" content="630">'))
        urls.append((f'/team/{code}/', '0.7', 'weekly'))

    # --- group pages
    for g in groups:
        mem = sorted(g['members'], key=lambda m: m['birth'])
        if not mem:
            continue
        gid = g['id']
        oldest, young = mem[0], mem[-1]
        title = f'{g["name"]} 멤버 나이 순서 (맏이 {oldest["name"]}) | 나이스타'
        desc = (f'{g["name"]} 멤버 {len(mem)}명의 나이를 순서대로 정리했습니다. 맏이 {oldest["name"]}, 막내 {young["name"]}, '
                f'나이 차이 {int(young["birth"][:4]) - int(oldest["birth"][:4])}살. 생일과 나이를 한눈에 보세요.')
        og = og_url('group', gid)
        ladder = ''.join(
            f'<li><span class="y">{m["birth"][:4]}</span><span><a class="nm" href="/star/{esc(m["id"])}/">{esc(m["name"])}</a>'
            f'<span class="sub"> · {esc(birth_text(m["birth"]))} · 만 {age_now(m["birth"])}세</span></span>'
            f'<span class="sub">{i + 1}번째</span></li>'
            for i, m in enumerate(mem))
        feats = (f'데뷔 {g["inc"]}년' if g.get('inc') else '')
        faqs = [(f'{g["name"]} 맏이는?', f'{oldest["name"]}({birth_text(oldest["birth"])})입니다.'),
                (f'{g["name"]} 막내는?', f'{young["name"]}({birth_text(young["birth"])})입니다.'),
                (f'{g["name"]} 멤버는 몇 명?', f'{len(mem)}명입니다.'),
                (f'{g["name"]} 나이 차이는?', f'맏이와 막내가 {int(young["birth"][:4]) - int(oldest["birth"][:4])}살 차이입니다.')]
        body = f"""<nav class="crumb"><a href="/">나이스타</a> › <a href="/?group={gid}">아이돌</a> › {esc(g['name'])}</nav>
<h1>{esc(g['name'])} 멤버 나이 순서</h1>
<p class="lead">{esc(g['name'])} 멤버 {len(mem)}명을 나이 순서로 정리했습니다. 맏이 {esc(oldest['name'])}, 막내 {esc(young['name'])}, 나이 차이 {int(young['birth'][:4]) - int(oldest['birth'][:4])}살입니다. {esc(feats)}</p>
{same_age_cards(mem, 8)}
<section>
<h2>{esc(g['name'])} 나이 사다리</h2>
<ul class="ladder">{ladder}</ul>
</section>
<section><h2>자주 묻는 질문</h2>{faq_html(faqs)}</section>
<div class="cta"><b>{esc(g['name'])} 응원 배틀에 참여하세요</b><p>이번 주 최애 그룹 응원 점유율을 확인하고 하루 한 표를 던져 보세요.</p><a href="https://naistar.kr/?battle=1">응원 배틀 열기 →</a></div>
"""
        write(f'group/{slug_of(gid)}/index.html',
              page(title, desc, f'{SITE}/group/{slug_of(gid)}/', f'{g["name"]} 멤버 나이 순서', og, 'website', body,
                   json.dumps(jsonld_faq(faqs), ensure_ascii=False), '<meta property="og:image:width" content="1200">\n<meta property="og:image:height" content="630">'))
        urls.append((f'/group/{slug_of(gid)}/', '0.6', 'weekly'))

    update_home_links(groups, by_year, teams, birth_counts)

    if mode == 'pages':
        finish_sitemap(urls)
        return

    # --- OG images
    draw_og(os.path.join(ROOT, 'og/star-default.png'), '동갑 스타 찾기', '내 출생연도만 고르면 끝 · 나이스타', 'naistar.kr')
    for y in sorted(by_year):
        draw_og(os.path.join(ROOT, f'og/year/{y}.png'), f'{y}년생', f'스타 {len(by_year[y])}명 · 만 {THIS_YEAR - y - 1}~{THIS_YEAR - y}세', f'naistar.kr/year/{y}')
    for t in teams:
        lst = [s for s in stars.values() if s['kind'] == 'bb' and s['team'][0] == t['c']]
        if not lst:
            continue
        avg = sum(age_now(s['birth']) for s in lst) / len(lst)
        draw_og(os.path.join(ROOT, f'og/team/{t["c"]}.png'), t['n'],
                f'선수 {len(lst)}명 · 평균 만 {avg:.1f}세', f'naistar.kr/team/{t["c"]}', hex_rgb(TCOL.get(t['c'], '#4B2BD6')))
    for g in groups:
        if not g['members']:
            continue
        mem = sorted(g['members'], key=lambda m: m['birth'])
        draw_og(os.path.join(ROOT, f'og/group/{slug_of(g["id"])}.png'), g['name'],
                f'맏이 {mem[0]["name"]} · 막내 {mem[-1]["name"]} · 멤버 {len(mem)}명',
                f'naistar.kr/group/{slug_of(g["id"])}')
    # birth pages: one card per day + hub card
    for md in BIRTH_ORDER:
        lst = sorted(by_mmdd.get(md, []), key=rank_key)
        if not lst:
            draw_og(os.path.join(ROOT, f'og/birth/{md}.png'), f'{md_label(md)}생',
                    '아직 등록된 스타가 없어요', f'naistar.kr/birth/{md}')
            continue
        years = sorted({int(s['birth'][:4]) for s in lst})
        draw_og(os.path.join(ROOT, f'og/birth/{md}.png'), f'{md_label(md)} 태어난 스타',
                f'{len(lst)}명 · {years[0]}~{years[-1]}년생 · {star_sign(int(md[:2]), int(md[3:]))}',
                f'naistar.kr/birth/{md}')
    draw_og(os.path.join(ROOT, 'og/birth/default.png'), '생일별 스타',
            '366일, 그날 태어난 스타를 한눈에', 'naistar.kr/birth')

    finish_sitemap(urls)


LASTMOD_FILE = os.path.join(ROOT, 'tools', 'lastmod.json')


def url_file(loc):
    return (loc.lstrip('/') + 'index.html') if loc.endswith('/') else loc.lstrip('/')


def update_home_links(groups, by_year, teams, birth_counts=None):
    """홈(index.html)의 seo-links 구간에 그룹·연도·구단 페이지로 가는 일반 링크를 넣는다.
    앱 화면은 자바스크립트로 그려져 검색엔진이 상세 페이지를 찾기 어렵기 때문."""
    path = os.path.join(ROOT, 'index.html')
    s = open(path, encoding='utf-8').read()
    a, b = '<!-- seo-links:start', '<!-- seo-links:end -->'
    if a not in s or b not in s:
        return
    top = sorted([g for g in groups if len(g['members']) >= 2], key=lambda g: (-g['sl'], g['name']))[:40]
    years = [y for y in sorted(by_year) if len(by_year[y]) >= 10]
    link = lambda href, txt: f'<a href="{href}">{esc(txt)}</a>'
    nl = '\n'
    birth_block = ''
    if birth_counts:
        lines = []
        for m in range(1, 13):
            days = ' · '.join(link(f'/birth/{m:02d}-{d:02d}/', f'{m}월 {d}일')
                             for d in range(1, MONTH_DAYS[m - 1] + 1))
            lines.append(f'   <b>{m}월</b> {days}')
        birth_block = ('   <h3><a href="/birth/">생일별 스타</a> (366일)</h3><p>' +
                       '<br>'.join(lines) + '</p>')
    blk = (a + ' (tools/gen_static_pages.py 가 자동으로 채움) -->' + nl +
           '  <nav class="seolinks" aria-label="나이스타 모아 보기">' + nl +
           '   <h3>아이돌 그룹 멤버 나이 순서</h3><p>' +
           ' · '.join(link(f'/group/{slug_of(g["id"])}/', g['name']) for g in top) + '</p>' + nl +
           '   <h3>출생연도별 스타 나이</h3><p>' +
           ' · '.join(link(f'/year/{y}/', f'{y}년생') for y in years) + '</p>' + nl +
           '   <h3>KBO 구단별 선수 나이</h3><p>' +
           ' · '.join(link(f'/team/{t["c"]}/', t['n']) for t in teams) + '</p>' + nl +
           birth_block + nl +
           '  </nav>' + nl + '  ' + b)
    i, j = s.index(a), s.index(b) + len(b)
    new = s[:i] + blk + s[j:]
    if new != s:
        with open(path, 'w', encoding='utf-8', newline='') as f:
            f.write(new)


def finish_sitemap(urls):
    """sitemap 의 lastmod 는 페이지 내용(해시)이 실제로 바뀐 날에만 갱신한다.
    모든 URL 이 같은 날짜면 검색엔진이 lastmod 를 무시하기 때문. 기록은 tools/lastmod.json."""
    try:
        prev = json.load(open(LASTMOD_FILE, encoding='utf-8'))
    except (OSError, ValueError):
        prev = {}
    today = date.today().isoformat()
    cur = {}
    for loc, _, _ in urls:
        f = url_file(loc)
        h = PAGE_HASH.get(f)
        if h is None and os.path.exists(os.path.join(ROOT, f)):
            h = hashlib.sha1(open(os.path.join(ROOT, f), 'rb').read()).hexdigest()[:16]
        old = prev.get(loc)
        cur[loc] = [h, old[1] if old and old[0] == h else today]
    with open(LASTMOD_FILE, 'w', encoding='utf-8', newline='') as fp:
        json.dump(cur, fp, ensure_ascii=False, indent=0, sort_keys=True)
    parts = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for loc, pr, ch in urls:
        parts.append('  <url>')
        parts.append(f'    <loc>{SITE}{loc}</loc>')
        parts.append(f'    <lastmod>{cur[loc][1]}</lastmod>')
        parts.append(f'    <changefreq>{ch}</changefreq>')
        parts.append(f'    <priority>{pr}</priority>')
        parts.append('  </url>')
    parts.append('</urlset>')
    write('sitemap.xml', '\n'.join(parts) + '\n')
    print(f'페이지 {len(urls) - 2}개 · sitemap URL {len(urls)}개')


if __name__ == '__main__':
    build(sys.argv[1] if len(sys.argv) > 1 else 'all')
