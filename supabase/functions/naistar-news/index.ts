// 나이스타 · 내 최애 뉴스 중계 함수
// Google News RSS(한국어)를 서버에서 읽어 JSON으로 내려준다. (브라우저 CORS 우회)
// 배포: Supabase 프로젝트 oaunkxraooxlrpqupbdr · 함수 이름 naistar-news
// 호출: GET /functions/v1/naistar-news?q=<검색식>&limit=40
//   q 예시: "김주원" ("NC 다이노스" OR "NC")  ·  "도훈" ("투어스" OR "TWS")
// 응답: { ok, q, count, fetchedAt, items:[{id,title,snippet,source,publishedAt,link}] }

const CORS: Record<string, string> = {
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Methods': 'GET, OPTIONS',
  'Access-Control-Allow-Headers': 'content-type, authorization, apikey, x-client-info',
  'Access-Control-Max-Age': '86400',
};

const CACHE_TTL_MS = 5 * 60 * 1000; // 같은 검색식은 5분간 메모리 캐시
const UPSTREAM = 'https://news.google.com/rss/search';

const cache = new Map<string, { at: number; body: string }>();
const hits = new Map<string, number[]>();

function json(data: unknown, status = 200, extra: Record<string, string> = {}) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { ...CORS, 'content-type': 'application/json; charset=utf-8', ...extra },
  });
}

function decodeEntities(s: string): string {
  return s
    .replace(/&#(\d+);/g, (_, n) => String.fromCodePoint(Math.min(Number(n) || 0, 0x10ffff)))
    .replace(/&#x([0-9a-f]+);/gi, (_, n) => String.fromCodePoint(Math.min(parseInt(n, 16) || 0, 0x10ffff)))
    .replace(/&nbsp;/g, ' ')
    .replace(/&quot;/g, '"')
    .replace(/&apos;/g, "'")
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&amp;/g, '&');
}

function stripTags(s: string): string {
  // RSS는 HTML을 한 번 더 이스케이프해 보내므로, 풀고 → 태그를 걷고 → 남은 엔티티를 다시 푼다.
  const once = decodeEntities(String(s || '')).replace(/<[^>]*>/g, ' ');
  return decodeEntities(once).replace(/\s+/g, ' ').trim();
}

// 제목 끝의 " - 언론사" 꼬리표를 떼어 낸다(언론사 이름과 맞을 때만).
function cleanTitle(raw: string, source: string): string {
  let t = stripTags(raw);
  const tail = t.match(/\s+[-–]\s+([^-]{1,40})$/);
  if (tail) {
    const cand = tail[1].trim();
    const norm = (x: string) => x.toLowerCase().replace(/[\s.]+/g, '');
    if (!source || norm(cand) === norm(source) || norm(source).includes(norm(cand)) || norm(cand).includes(norm(source))) {
      t = t.slice(0, t.length - tail[0].length).trim();
    }
  }
  return t;
}

// RSS 설명에는 기사 요약문이 없고 제목·언론사가 반복될 뿐이다. 중복을 걷어 내고
// 실제로 남는 문장이 있으면 요약으로 쓰고, 없으면 제목의 뒷절(…)을 떼어 요약 줄로 옮긴다.
// (한국어 제목은 '요지…풀이' 구조가 많아 제목과 요약이 겹치지 않게 나뉜다)
function splitTitleAndSnippet(desc: string, rawTitle: string, source: string): { title: string; snippet: string } {
  let body = stripTags(desc);
  for (const dup of [rawTitle, source]) {
    if (!dup) continue;
    body = body.split(dup).join(' ');
  }
  body = body.replace(/^[\s·|,\-–]+|[\s·|,\-–]+$/g, '').replace(/\s+/g, ' ').trim();
  if (body.length >= 15) return { title: rawTitle, snippet: body.slice(0, 180) };

  const parts = rawTitle.split(/\s*(?:…+|\.{3,})\s*/).map((s) => s.trim()).filter(Boolean);
  if (parts.length > 1) {
    const lead = parts[0];
    const tail = parts.slice(1).join(' ');
    if (lead.length >= 10 && tail.length >= 10 && tail.length <= 120 && tail !== rawTitle) {
      return { title: lead + '…', snippet: tail };
    }
  }
  return { title: rawTitle, snippet: '' };
}

type NewsItem = {
  id: string;
  title: string;
  snippet: string;
  source: string;
  publishedAt: string;
  link: string;
};

function parseRss(xml: string, limit: number): NewsItem[] {
  const out: NewsItem[] = [];
  const seen = new Set<string>();
  const blocks = xml.match(/<item>[\s\S]*?<\/item>/g) || [];
  for (const block of blocks) {
    const pick = (tag: string) => {
      const m = block.match(new RegExp(`<${tag}(?:\\s[^>]*)?>([\\s\\S]*?)</${tag}>`));
      return m ? m[1] : '';
    };
    const rawTitle = pick('title');
    if (!rawTitle) continue;
    const cd = (s: string) => s.replace(/^\s*<!\[CDATA\[/, '').replace(/\]\]>\s*$/, '');
    const source = stripTags(cd(block.match(/<source(?:\s[^>]*)?>([\s\S]*?)<\/source>/)?.[1] || ''));
    const split = splitTitleAndSnippet(cd(pick('description')), cleanTitle(cd(rawTitle), source), source);
    const title = split.title;
    const snippet = split.snippet;
    const link = stripTags(cd(pick('link')));
    const guid = stripTags(cd(pick('guid'))) || link;
    const dateRaw = stripTags(cd(pick('pubDate')));
    const t = Date.parse(dateRaw);
    const publishedAt = Number.isFinite(t) ? new Date(t).toISOString() : '';
    const key = (title.replace(/\s+/g, '') + '|' + source).toLowerCase();
    if (!title || !link || seen.has(key)) continue;
    seen.add(key);
    out.push({ id: guid, title, snippet, source, publishedAt, link });
  }
  out.sort((a, b) => (b.publishedAt || '').localeCompare(a.publishedAt || ''));
  return out.slice(0, limit);
}

async function fetchRss(q: string): Promise<string> {
  const url = `${UPSTREAM}?q=${encodeURIComponent(q)}&hl=ko&gl=KR&ceid=KR:ko`;
  let lastErr: unknown = null;
  for (let attempt = 0; attempt < 2; attempt++) {
    try {
      const r = await fetch(url, {
        headers: {
          'user-agent': 'Mozilla/5.0 (compatible; NaistarNews/1.0; +https://naistar.kr/)',
          'accept': 'application/rss+xml, application/xml;q=0.9, */*;q=0.8',
          'accept-language': 'ko-KR,ko;q=0.9',
        },
        signal: AbortSignal.timeout(8000),
      });
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return await r.text();
    } catch (e) {
      lastErr = e;
      if (attempt === 0) await new Promise((res) => setTimeout(res, 350));
    }
  }
  throw lastErr instanceof Error ? lastErr : new Error('upstream_failed');
}

function limited(ip: string): boolean {
  const now = Date.now();
  const arr = (hits.get(ip) || []).filter((t) => now - t < 60_000);
  arr.push(now);
  hits.set(ip, arr);
  if (hits.size > 500) hits.clear();
  return arr.length > 90; // 같은 IP 분당 90회까지
}

export async function handleRequest(req: Request): Promise<Response> {
  if (req.method === 'OPTIONS') return new Response('ok', { headers: CORS });
  if (req.method !== 'GET') return json({ ok: false, error: 'method_not_allowed' }, 405);

  const url = new URL(req.url);
  const q = String(url.searchParams.get('q') || '').replace(/[\u0000-\u001f]/g, ' ').replace(/\s+/g, ' ').trim();
  const limitRaw = Number(url.searchParams.get('limit') || 40);
  const limit = Math.min(Math.max(Number.isFinite(limitRaw) ? limitRaw : 40, 1), 60);
  if (q.length < 1 || q.length > 90) return json({ ok: false, error: 'invalid_query' }, 400);

  const ip = req.headers.get('x-forwarded-for')?.split(',')[0].trim() || 'unknown';
  if (limited(ip)) return json({ ok: false, error: 'too_many_requests' }, 429, { 'retry-after': '30' });

  const key = q + '|' + limit;
  const hit = cache.get(key);
  if (hit && Date.now() - hit.at < CACHE_TTL_MS) {
    return new Response(hit.body, {
      headers: {
        ...CORS,
        'content-type': 'application/json; charset=utf-8',
        'cache-control': 'public, max-age=120, s-maxage=300',
        'x-naistar-cache': 'hit',
      },
    });
  }

  try {
    const xml = await fetchRss(q);
    const items = parseRss(xml, limit);
    const body = JSON.stringify({ ok: true, q, count: items.length, fetchedAt: new Date().toISOString(), items });
    cache.set(key, { at: Date.now(), body });
    if (cache.size > 300) cache.clear();
    return new Response(body, {
      headers: {
        ...CORS,
        'content-type': 'application/json; charset=utf-8',
        'cache-control': 'public, max-age=120, s-maxage=300',
        'x-naistar-cache': 'miss',
      },
    });
  } catch (e) {
    return json({ ok: false, error: 'upstream_unavailable', detail: String((e as Error)?.message || e) }, 502);
  }
}

// Deno(Supabase Edge Runtime)에서만 서버를 띄운다. Node 테스트에서는 import만 한다.
declare const Deno: { serve: (h: (r: Request) => Promise<Response>) => unknown } | undefined;
if (typeof Deno !== 'undefined' && Deno && typeof Deno.serve === 'function') {
  Deno.serve(handleRequest);
}
