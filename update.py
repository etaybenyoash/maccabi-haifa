#!/usr/bin/env python3
"""Collects Maccabi Haifa facts from Walla Sport into facts.json.

Usage: python3 -I update.py OUT_DIR
Writes OUT_DIR/facts.json (everything a page needs except the player ratings,
which the morning task writes from the match report) and OUT_DIR/match.txt
(the last match report as plain text, for reading).
"""
import html, json, re, sys, urllib.request, datetime

BASE = 'https://sports.walla.co.il'
TEAM = 'מכבי חיפה'
LEAGUE, TEAM_ID = 2913, 740


def get(path):
    req = urllib.request.Request(BASE + path, headers={'User-Agent': 'maccabi-kids-tracker/1.0'})
    with urllib.request.urlopen(req, timeout=40) as r:
        return r.read().decode('utf-8', 'ignore')


def tokens(page):
    t = re.sub(r'<script.*?</script>|<style.*?</style>', '', page, flags=re.S)
    t = html.unescape(re.sub(r'<[^>]+>', '\n', t))
    return [x.strip() for x in t.split('\n') if x.strip()]


def table(tok):
    i = tok.index('נק')
    rows = []
    for k in range(1, 15):
        j = tok.index(str(k), i) if k == 1 else j
        name = tok[j + 1]
        p = j + 2
        if tok[p] == '*':
            p += 1
        g, w, d, l, ga_gf, pts = tok[p:p + 6]
        ga, gf = ga_gf.split('-')
        rows.append(dict(pos=k, team=name, p=int(g), w=int(w), d=int(d), l=int(l), gf=int(gf), ga=int(ga), pts=int(pts)))
        j = p + 6
    notes = [x for x in tok if x.startswith('ל') and 'הופחתו' in x]
    return rows, notes


def fixtures(tok, page):
    i = tok.index('לוח משחקים')
    end = tok.index('סטטיסטיקות אישיות')
    seg = tok[i + 1:end]
    links = re.findall(r'href="/item/(\d+)" aria-label="לסיקור המשחק"', page)
    out, k, li = [], 0, 0
    date_re = re.compile(r'^\d\d/\d\d/\d{4}$')
    while k < len(seg):
        if not date_re.match(seg[k]):
            k += 1
            continue
        f = dict(date=seg[k], time=seg[k + 1])
        k += 2
        if seg[k].startswith('אצטדיון'):
            f['venue'] = seg[k]
            k += 1
        f['home'] = seg[k]
        k += 1
        if seg[k].startswith('('):
            f['ht_home'] = int(seg[k].strip('()'))
            h, a = seg[k + 1].split(':')
            f['hg'], f['ag'] = int(h), int(a)
            f['ht_away'] = int(seg[k + 2].strip('()'))
            k += 3
        f['away'] = seg[k]
        f['round'] = seg[k + 1]
        k += 2
        if k < len(seg) and seg[k] == 'לסיקור המשחק':
            f['link'] = f'{BASE}/item/{links[li]}' if li < len(links) else None
            li += 1
            k += 1
        dd, mm, yy = f['date'].split('/')
        f['iso'] = f'{yy}-{mm}-{dd}T{f["time"]}:00+02:00'
        out.append(f)
    return out


def squad(tok):
    i = tok.index('מאמן', tok.index('סגל'))
    coach = tok[i + 1]
    groups, cur = {}, None
    for x in tok[i + 2:]:
        if x in ('שוערים', 'הגנה', 'קישור', 'התקפה'):
            cur = x
            groups[cur] = []
            continue
        if x.startswith('כתבות בנושא'):
            break
        if cur:
            groups[cur].append(x)
    return coach, groups


def stat(n):
    tok = tokens(get(f'/stats?leagueId={LEAGUE}&stat={n}&teamId={TEAM_ID}'))
    i = tok.index('קבוצה', tok.index('שחקן'))
    title = tok[tok.index('שחקן') - 1]
    rows, name = [], []
    for x in tok[i + 1:]:
        if x == TEAM:
            continue
        if x.isdigit():
            rows.append(dict(name=' '.join(name), v=int(x)))
            name = []
        elif x.startswith(title):
            break
        else:
            name.append(x)
    return title, rows


def match(url):
    page = get(url.replace(BASE, ''))
    # header: team names in order and their goal lists
    head = page[page.find('class="bottom-box"'):]
    head = head[:head.find('</section>')]
    names = re.findall(r'class="team-name">([^<]+)<', head)
    parts = re.split(r'class="team-name">[^<]+<', head)
    # Walla puts team 1's name, then its goals, then the score, then team 2's goals and name
    t1 = re.findall(r'class="event-li">([^<]+)<', parts[1].split('bottom-box-score')[0]) if len(parts) > 1 else []
    t2 = re.findall(r'class="event-li">([^<]+)<', parts[1].split('bottom-box-score')[1]) if len(parts) > 1 and 'bottom-box-score' in parts[1] else []
    goals = {names[0]: t1, names[1]: t2} if len(names) == 2 else {}
    tok = tokens(page)
    title = next((t for t in tok if TEAM in t and ('ניצחה' in t or 'הפסידה' in t or 'תיקו' in t or ':' in t)), '')
    text = '\n'.join(tok)
    m = re.search(r'\n\d\d\.\d\d\.\d{4} / \d\d:\d\d\n', text)
    a = text.rfind('\n', 0, text.rfind('\n', 0, m.start())) if m else 0
    b = text.find('טרם התפרסמו תגובות')
    return dict(link=url, title=title, goals=goals), text[a:b if b > 0 else None]


def main(out):
    page = get(f'/team/{TEAM_ID}/{LEAGUE}')
    tok = tokens(page)
    rows, notes = table(tok)
    fx = fixtures(tok, page)
    coach, sq = squad(tok)
    stats = {}
    for n, key in ((3, 'goals'), (4, 'assists'), (7, 'yellow'), (8, 'red'), (5, 'sub_apps')):
        try:
            stats[key] = stat(n)[1]
        except Exception as e:  # a list can be empty early in the season
            stats[key] = []
    played = [f for f in fx if 'hg' in f]
    last, report = (match(played[-1]['link']) if played and played[-1].get('link') else (None, ''))
    facts = dict(
        updated=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='minutes'),
        source='וואלה ספורט', table=rows, table_notes=notes, fixtures=fx,
        stats=stats, coach=coach, squad=sq, last=last)
    json.dump(facts, open(f'{out}/facts.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    open(f'{out}/match.txt', 'w', encoding='utf-8').write(report)
    print(f'table {len(rows)} rows, fixtures {len(fx)} ({len(played)} played), last: {last and last["title"]}')


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else '.')
