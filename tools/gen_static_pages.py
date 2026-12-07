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
import html
import json
import math
import os
import re
import shutil
import sys
import unicodedata
from datetime import date
from urllib.parse import quote

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = 'https://naistar.kr'
KIMG = 'https://6ptotvmi5753.edge.naverncp.com/KBO_IMAGE/'
FONT = '/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.otf'
TODAY = date(2026, 12, 6)   # 빌드 기준일(사이트 데이터 버전과 함께 갱신)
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
    if e.get('kbo'):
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
        groups.append({'id': g.get('id'), 'name': norm(g.get('n')), 'inc': g.get('inc') or '',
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
            'h': p.get('h') or '',
        })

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
.cta{background:linear-gradient(135deg,#6C4DFF,#A24DFF);color:#fff;border-radius:1rem;padding:1rem;margin:1rem 0;text-align:center}
.cta b{display:block;font-size:1.05rem;margin-bottom:.2rem}
.cta p{margin:0 0 .7rem;font-size:.86rem;opacity:.9}
.cta a{background:#fff;color:#5B3BE8!important;border-radius:999px;padding:.55rem 1.1rem;font-weight:900;font-size:.9rem;display:inline-block;text-decoration:none!important}
footer{color:var(--mute);font-size:.78rem;padding:2rem 0 3rem;text-align:center;line-height:1.8}
footer a{color:var(--mute);text-decoration:underline}
@media(max-width:520px){h1{font-size:1.32rem}.hero .ph{width:5.4rem;height:6.8rem}section{padding:.8rem}}
"""


def page(title, desc, canonical, ogtitle, ogimage, ogtype, body, jsonld, ogdim=''):
    return f"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{esc(canonical)}">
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
<link rel="stylesheet" href="/assets/seo.css?v=20261206b">
<script type="application/ld+json">{jsonld}</script>
</head>
<body>
<header class="top"><div class="wrap"><b>🌟 나이스타</b><a class="open" href="https://naistar.kr/">앱 열기</a></div></header>
<main class="wrap">
{body}
</main>
<footer class="wrap">
<p>나이스타는 연예인·아이돌·프로야구 선수의 나이를 비교하고 동갑 스타를 찾는 무료 웹 앱입니다.</p>
<p>인물 정보는 Wikidata, 사진은 Wikimedia Commons, 야구 기록·사진은 KBO 공식 홈페이지(koreabaseball.com) 자료를 이용합니다. 재미로 보는 앱이며 공식 자료가 아닙니다.</p>
<p><a href="https://naistar.kr/">나이스타 홈</a> · <a href="https://naistar.kr/privacy.html">개인정보 처리방침</a> · 문의 hello@aitestu.com</p>
<p>© 2026 나이스타 · 운영 워니메이커스</p>
</footer>
</body>
</html>
"""


def hero_block(e, age):
    ph = photo_url(e, 320)
    thumb = (f'<img src="{esc(ph)}" alt="{esc(e["name"])} 사진" loading="lazy" referrerpolicy="no-referrer" '
             f'onerror="this.parentNode.textContent=\'{esc(e["name"][:1])}\'">') if ph else esc(e['name'][:1])
    rows = [('출생', birth_text(e['birth']))]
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
</div></div>"""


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


def write(path, text):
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


# ── build pages ────────────────────────────────────────────────────────────
def build(mode='all'):
    stars, by_year, groups, teams = load()
    # 기존 파일은 덮어쓴다(디렉터리 삭제는 파일 수가 많아 매우 느리므로 하지 않는다).
    # 구조가 바뀌어 없어진 페이지만 지우려면 tools/prune_static_pages.py 참고.

    write('assets/seo.css', CSS.strip() + '\n')
    urls = [('/', '1.0', 'daily'), ('/privacy.html', '0.3', 'yearly')]
    total = len(stars)
    print(f'엔티티 {total}명 · 연도 {len(by_year)} · 그룹 {len(groups)} · 구단 {len(teams)}')

    # --- star pages
    for e in stars.values():
        age = age_now(e['birth'], e.get('death'))
        if age is None:
            continue
        y = int(e['birth'][:4])
        same_all = [s for s in by_year.get(y, []) if s['id'] != e['id'] and s['name'] != e['name']]
        same_all.sort(key=rank_key)
        same = s_same = same_all[:8]
        same_count = len(same_all)
        role = e['role'] or (e['group'][0] if e.get('group') else '')
        dname = display_name(e)
        # 소개 문장: 소속·직업을 아는 경우에만 붙인다(모르면 "스타입니다." 같은 빈 문장을 넣지 않음).
        if e['kind'] == 'bb':
            kind_sent = f'{e["team"][1]} 소속 프로야구 선수입니다.'
        elif e.get('group'):
            kind_sent = f'{e["group"][0]} 멤버입니다.'
        elif e.get('role'):
            kind_sent = f'직업은 {e["role"]}입니다.'
        else:
            kind_sent = ''
        title = f'{dname} 나이·생일 ({y}년생) | 나이스타'
        paren = ', '.join(x for x in (e.get('stage'), role) if x)
        desc = (f'{e["name"]}{"(" + paren + ")" if paren else ""}{josa(e["name"], ("은", "는"))} '
                f'{birth_text(e["birth"])}생, {"향년" if e.get("death") else "만"} {age}세입니다. '
                f'{y}년생 동갑 스타 {same_count}명과 나이·생일을 비교하고 나이스타에서 응원해 보세요.')
        if len(desc) > 155:
            desc = desc[:152] + '…'
        og = photo_url(e, 1200) if e.get('img') else f'{SITE}/og/star-default.png'
        faqs = [
            (f'{e["name"]} 나이는?',
             (f'향년 {age}세입니다. {birth_text(e["birth"])}생, {birth_text(e["death"])} 별세.' if e.get('death') else
              f'만 {age}세입니다({TODAY.year}년 {TODAY.month}월 기준). {birth_text(e["birth"])}생입니다.')),
            (f'{e["name"]} 생일은?', f'{mmdd(e["birth"])}입니다.'),
            (f'{e["name"]}{josa(e["name"], ("과", "와"))} 동갑인 스타는?', (', '.join(s['name'] for s in same_all[:5]) or '아직 없습니다.') +
             f' 등 {y}년생 스타를 나이스타에서 볼 수 있습니다.'),
        ]
        if e['kind'] == 'bb':
            faqs.append((f'{e["name"]} 소속팀은?', f'{e["team"][1]}입니다.' +
                         (f' 포지션은 {e["pos"]}입니다.' if e.get('pos') else '')))
        crumbs = (f'<a href="/">나이스타</a> › <a href="/year/{y}/">{y}년생</a> › {esc(e["name"])}')
        if e['kind'] == 'bb':
            crumbs = f'<a href="/">나이스타</a> › <a href="/team/{e["team"][0]}/">{esc(e["team"][2])}</a> › {esc(e["name"])}'
        if e['kind'] != 'bb' and e.get('group'):
            crumbs = f'<a href="/">나이스타</a> › <a href="/group/{e["group"][1]}/">{esc(e["group"][0])}</a> › {esc(e["name"])}'
        body = f"""<nav class="crumb">{crumbs}</nav>
<h1>{esc(dname)} 나이·생일</h1>
<p class="lead">{esc(dname)}{josa(dname, ('은', '는'))} {esc(birth_text(e['birth']))}생으로 {'향년' if e.get('death') else '만'} {age}세입니다.{(' ' + esc(kind_sent)) if kind_sent else ''}</p>
{hero_block(e, age)}
<section>
<h2>같은 {y}년생 동갑 스타</h2>
{same_age_cards(same)}
<p class="note" style="margin:.7rem 0 0"><a href="/year/{y}/">{y}년생 스타 전체 보기 →</a></p>
</section>
<section>
<h2>{esc(e['name'])} 자주 묻는 질문</h2>
{faq_html(faqs)}
</section>
<div class="cta"><b>{esc(e['name'])}의 실시간 인기 순위는?</b><p>나이스타에서 하트·한 줄 답글로 응원하고 동갑 스타와 나이를 비교해 보세요.</p><a href="https://naistar.kr/?star={quote(e['id'])}">나이스타에서 열기 →</a></div>
"""
        ogdim = '' if e.get('img') else '<meta property="og:image:width" content="1200">\n<meta property="og:image:height" content="630">'
        write(f'star/{slug_of(e["id"])}/index.html',
              page(title, desc, f'{SITE}/star/{slug_of(e["id"])}/',
                   f'{dname} · {birth_text(e["birth"])} · {"향년" if e.get("death") else "만"} {age}세', og, 'profile', body,
                   json.dumps(jsonld_faq(faqs), ensure_ascii=False), ogdim))
        urls.append((f'/star/{slug_of(e["id"])}/', '0.6', 'weekly'))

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

    finish_sitemap(urls)


def finish_sitemap(urls):
    parts = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for loc, pr, ch in urls:
        parts.append('  <url>')
        parts.append(f'    <loc>{SITE}{loc}</loc>')
        parts.append(f'    <lastmod>{TODAY.isoformat()}</lastmod>')
        parts.append(f'    <changefreq>{ch}</changefreq>')
        parts.append(f'    <priority>{pr}</priority>')
        parts.append('  </url>')
    parts.append('</urlset>')
    write('sitemap.xml', '\n'.join(parts) + '\n')
    print(f'페이지 {len(urls) - 2}개 · sitemap URL {len(urls)}개')


if __name__ == '__main__':
    build(sys.argv[1] if len(sys.argv) > 1 else 'all')
