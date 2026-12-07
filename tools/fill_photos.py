#!/usr/bin/env python3
"""사진이 없는 인물·아이돌 멤버에게 위키미디어 공용(Commons) 사진을 채운다.

1) 위키데이터 대표 이미지(P18)
2) 없으면 Commons 구조화 데이터에서 '이 인물이 찍힌 사진'(P180=QID) 검색 결과 중 첫 번째 인물 사진
또한 이미 들어 있는 파일이 Commons 에서 삭제·이름변경돼 깨진 경우도 찾아 같은 방법으로 바꾼다.

저작자·라이선스는 tools/photo_credits.json 에 모아 두고, 정적 페이지의 사진 출처 표기에 쓴다.
야구 선수(baseball.json)는 위키데이터 ID가 없어 대상에서 제외한다.

사용법: python tools/fill_photos.py [--dry]
"""
import html
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UA = 'naistar-photo-filler/1.0 (https://naistar.kr)'
WD = 'https://www.wikidata.org/w/api.php'
CM = 'https://commons.wikimedia.org/w/api.php'
IMG_EXT = re.compile(r'\.(jpe?g|png|webp|tiff?)$', re.I)
# 인물 사진이 아닐 가능성이 큰 파일명(서명, 로고, 앨범 커버 등)은 건너뛴다.
BAD_NAME = re.compile(r'signature|logo|autograph|album|cover|poster|chart|map|flag|서명|로고|포스터'
                      r'|단체| and |;| vs\.? |—|actors|members', re.I)
# 사람이 직접 확인해 다른 사람·단체 사진으로 판정한 파일(자동 선택에서 제외)
REJECT = {
    'Yonex IFB 2013 - Eightfinal - Chan Yun Lung-Lee Hei-chun — Hoon Thien How-Tan Wee Kiong 03.jpg',
    '(남자가 사랑할 때) 사나이들이 말하는 진짜 사나이 황정민 강민아 2m15s.jpg',
    'Director Song Il-gon; Actors Kim Hye-ja and Park Seo-kyung at the 2026 Busan International Film Festival.jpg',
    'Kyeong Kang (3727265386).jpg',
}


def name_keys(names):
    keys = [re.sub(r'[^a-z0-9가-힣]', '', n.lower()) for n in names if n]
    return [k for k in keys if len(k) >= 2]


def good_file(name, keys):
    """파일명에 본인 이름이 들어 있고, 서명·로고·단체 사진이 아닌 인물 사진 파일인지."""
    flat = re.sub(r'[^a-z0-9가-힣]', '', name.lower())
    return (IMG_EXT.search(name) and not BAD_NAME.search(name) and name not in REJECT
            and any(k in flat for k in keys))


def get(url, params, tries=4):
    q = urllib.parse.urlencode({**params, 'format': 'json', 'formatversion': 2})
    for t in range(tries):
        try:
            # 제목 50개씩 묶으면 GET 주소가 너무 길어지므로(414) POST 로 보낸다.
            req = urllib.request.Request(url, data=q.encode(), headers={
                'User-Agent': UA, 'Content-Type': 'application/x-www-form-urlencoded'})
            with urllib.request.urlopen(req, timeout=40) as r:
                return json.load(r)
        except Exception as e:  # 429/5xx 등은 잠시 쉬고 재시도
            if t == tries - 1:
                raise
            time.sleep(3 * (t + 1))


def chunks(lst, n):
    for i in range(0, len(lst), n):
        yield lst[i:i + n]


def wikidata_p18(qids):
    out = {}
    for part in chunks(qids, 50):
        j = get(WD, {'action': 'wbgetentities', 'ids': '|'.join(part), 'props': 'claims'})
        for qid, ent in (j.get('entities') or {}).items():
            for c in (ent.get('claims') or {}).get('P18', []):
                v = c.get('mainsnak', {}).get('datavalue', {}).get('value')
                if v and c.get('rank') != 'deprecated' and IMG_EXT.search(v):
                    out[qid] = v
                    if c.get('rank') == 'preferred':
                        break
        time.sleep(0.5)
    return out


def commons_depicts(qid, names):
    """P180(묘사 대상)=qid 인 Commons 사진 중 파일명에 그 사람 이름이 들어간 것만 고른다
    (단체 사진·다른 사람 사진이 잘못 붙는 것을 막기 위해)."""
    j = get(CM, {'action': 'query', 'list': 'search', 'srnamespace': 6, 'srlimit': 20,
                 'srsearch': f'haswbstatement:P180={qid} filetype:bitmap'})
    keys = name_keys(names)
    for hit in j.get('query', {}).get('search', []):
        name = hit['title'].split(':', 1)[1]
        if good_file(name, keys):
            return name
    return ''


def wikipedia_images(qids, names):
    """한국어·영어 위키백과 문서의 대표 이미지 중 자유 이용(pilicense=free) 사진."""
    links = {}
    for part in chunks(qids, 50):
        j = get(WD, {'action': 'wbgetentities', 'ids': '|'.join(part), 'props': 'sitelinks',
                     'sitefilter': 'kowiki|enwiki'})
        for q, ent in (j.get('entities') or {}).items():
            for site, v in (ent.get('sitelinks') or {}).items():
                links.setdefault(site, {})[v['title']] = q
        time.sleep(0.3)
    out = {}
    for site, host in (('kowiki', 'ko'), ('enwiki', 'en')):
        titles = list(links.get(site, {}))
        for part in chunks(titles, 50):
            j = get(f'https://{host}.wikipedia.org/w/api.php',
                    {'action': 'query', 'titles': '|'.join(part), 'prop': 'pageimages', 'piprop': 'name',
                     'pilicense': 'free', 'redirects': 1})
            q = j.get('query', {})
            nm = {x['from']: x['to'] for x in q.get('normalized', [])}
            rd = {x['from']: x['to'] for x in q.get('redirects', [])}
            pages = {pg['title']: pg for pg in q.get('pages', [])}
            for t in part:
                tt = nm.get(t, t)
                pg = pages.get(rd.get(tt, tt))
                qid = links[site][t]
                if pg and pg.get('pageimage') and qid not in out:
                    f = pg['pageimage'].replace('_', ' ')
                    if good_file(f, name_keys(names.get(qid, ()))):
                        out[qid] = f
            time.sleep(0.3)
    return out


def strip_html(s):
    return html.unescape(re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', '', s or ''))).strip()


def file_info(names):
    """파일명 → {'ok':bool, 'lic':..., 'au':..., 'redir':새 파일명}"""
    out = {}
    for part in chunks(names, 50):
        j = get(CM, {'action': 'query', 'titles': '|'.join('File:' + n for n in part),
                     'prop': 'imageinfo', 'iiprop': 'extmetadata', 'redirects': 1,
                     'iiextmetadatafilter': 'LicenseShortName|Artist'})
        q = j.get('query', {})
        norm = {x['from']: x['to'] for x in q.get('normalized', [])}
        redir = {x['from']: x['to'] for x in q.get('redirects', [])}
        pages = {pg['title']: pg for pg in q.get('pages', [])}
        for n in part:
            t = norm.get('File:' + n, 'File:' + n)
            t = redir.get(t, t)
            pg = pages.get(t)
            if not pg or pg.get('missing') or not pg.get('imageinfo'):
                out[n] = {'ok': False}
                continue
            md = pg['imageinfo'][0].get('extmetadata', {})
            out[n] = {'ok': True,
                      'lic': strip_html(md.get('LicenseShortName', {}).get('value'))[:40],
                      'au': strip_html(md.get('Artist', {}).get('value'))[:80],
                      'name': t.split(':', 1)[1]}
        time.sleep(0.5)
    return out


def dump(path, data):
    with open(path, 'w', encoding='utf-8', newline='') as f:
        json.dump(data, f, ensure_ascii=False, separators=(',', ':'))


def main():
    dry = '--dry' in sys.argv
    pp = os.path.join(ROOT, 'people.json')
    ip = os.path.join(ROOT, 'idols.json')
    people = json.load(open(pp, encoding='utf-8'))
    idols = json.load(open(ip, encoding='utf-8'))
    groups = idols if isinstance(idols, list) else idols['groups']

    recs = [x for lst in people.values() for x in lst] + [m for g in groups for m in g['m']]
    recs = [r for r in recs if re.fullmatch(r'Q\d+', str(r.get('i') or ''))]

    # 1) 이미 있는 사진 중 깨진 것 확인
    have = sorted({r['im'] for r in recs if r.get('im')})
    print(f'기존 사진 {len(have)}개 확인 중…')
    info = file_info(have)
    broken = {n for n, v in info.items() if not v['ok']}
    print(f'  깨진 파일 {len(broken)}개')

    need = sorted({r['i'] for r in recs if not r.get('im') or r['im'] in broken})
    print(f'사진이 필요한 인물 {len(need)}명 (중복 제외)')

    names = {}
    for r in recs:
        names.setdefault(r['i'], set()).update({r.get('n') or '', r.get('e') or '', r.get('p') or ''})
    found = wikidata_p18(need)
    print(f'  위키데이터 대표 이미지로 찾음 {len(found)}명')
    for q, f in wikipedia_images([q for q in need if q not in found], names).items():
        found.setdefault(q, f)
    print(f'  + 위키백과 문서 사진까지 {len(found)}명')
    rest = [q for q in need if q not in found]
    for k, q in enumerate(rest, 1):
        f = commons_depicts(q, names.get(q, ()))
        if f:
            found[q] = f
        if k % 50 == 0:
            print(f'  Commons 검색 {k}/{len(rest)}')
        time.sleep(0.15)
    print(f'  합계 찾음 {len(found)}명 / {len(need)}명')

    meta = file_info(sorted(set(found.values())))
    found = {q: f for q, f in found.items() if meta.get(f, {}).get('ok')}

    changed = 0
    filled = []
    for r in recs:
        if r['i'] in found and (not r.get('im') or r['im'] in broken):
            f = found[r['i']]
            m = meta[f]
            r['im'] = m.get('name') or f
            changed += 1
            filled.append((r['i'], r['n'], r['im']))
    print(f'채운 레코드 {changed}개')
    still = sorted({(r['i'], r['n']) for r in recs if not r.get('im') or r['im'] in broken})
    print(f'여전히 사진 없음 {len(still)}명')

    # 저작자·라이선스는 앱이 내려받는 people.json 을 키우지 않도록 별도 파일에 둔다(정적 페이지 생성기가 사용).
    credits = {}
    for d in (info, meta):
        for n, v in d.items():
            if v.get('ok') and (v.get('au') or v.get('lic')):
                credits[v.get('name') or n] = [v.get('au', ''), v.get('lic', '')]
    report = os.path.join(ROOT, 'tools', 'photo_report.json')
    if not dry:
        with open(os.path.join(ROOT, 'tools', 'photo_credits.json'), 'w', encoding='utf-8', newline='') as f:
            json.dump(credits, f, ensure_ascii=False, separators=(',', ':'), sort_keys=True)
        dump(pp, people)
        dump(ip, idols)
    with open(report, 'w', encoding='utf-8') as f:
        json.dump({'filled': filled, 'broken_before': sorted(broken), 'still_missing': still},
                  f, ensure_ascii=False, indent=1)
    print('보고서:', report)


if __name__ == '__main__':
    main()
