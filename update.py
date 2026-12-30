#!/usr/bin/env python3
"""Collects Maccabi Haifa facts from Walla Sport.

Usage:
  python3 -I update.py OUT_DIR            writes OUT_DIR/facts.json and OUT_DIR/match.txt
  python3 -I update.py OUT_DIR data.json  also rewrites data.json for the app: fresh facts,
      plus the "game" section. When the last match is the one already in data.json, its
      "game" (which may hold hand-written ratings) is kept. For a new match an automatic
      "game" is built from the report: scorers, line-up and simple ratings.
"""
import html, json, re, sys, urllib.request, datetime

BASE = 'https://sports.walla.co.il'
TEAM = 'מכבי חיפה'
LEAGUE, TEAM_ID = 2913, 740
CUPS = ((2923, 'גביע המדינה'), (2909, 'גביע הטוטו'))  # 2026/27 competitions on Walla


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
    ends = [tok.index(w, i) for w in ('סטטיסטיקות אישיות', 'סגל', 'כתבות בנושא מכבי חיפה') if w in tok[i:]]
    end = min(ends) if ends else len(tok)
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


def league_stat(n, teams):
    """A league-wide list from Walla: [{name, team, v}], best first."""
    tok = tokens(get(f'/stats?leagueId={LEAGUE}&stat={n}'))
    i = tok.index('קבוצה', tok.index('שחקן'))
    title = tok[tok.index('שחקן') - 1]
    rows, name, team = [], [], None
    for x in tok[i + 1:]:
        if x.startswith(title):
            break
        if x in teams:
            team = x
        elif x.isdigit() and team:
            rows.append(dict(name=' '.join(name), team=team, v=int(x)))
            name, team = [], None
        else:
            name.append(x)
    return rows


def league(rows):
    """League kings: scorers, assists, goal involvement, cards, and best attack and defence."""
    teams = [r['team'] for r in rows]
    out = {}
    for n, key in ((3, 'goals'), (4, 'assists'), (7, 'yellow'), (8, 'red')):
        try:
            out[key] = league_stat(n, teams)
        except Exception:
            out[key] = []
    inv = {}
    for key in ('goals', 'assists'):
        for r in out[key]:
            k = (r['name'], r['team'])
            inv.setdefault(k, dict(name=r['name'], team=r['team'], g=0, a=0))
            inv[k]['g' if key == 'goals' else 'a'] += r['v']
    # full lists, so the app can show where Maccabi Haifa's best player stands
    out['involvement'] = sorted(({**x, 'v': x['g'] + x['a']} for x in inv.values()), key=lambda x: (-x['v'], -x['g']))
    out['attack'] = sorted(({'team': r['team'], 'v': r['gf']} for r in rows), key=lambda x: -x['v'])
    out['defence'] = sorted(({'team': r['team'], 'v': r['ga']} for r in rows), key=lambda x: x['v'])
    return out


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
    st = re.search(r'class="top-box-big-span">([^<]*)<', page)
    return dict(link=url, title=title, goals=goals, status=st.group(1).strip() if st else ''), text[a:b if b > 0 else None]


POS = {'שוערים': 'שוער', 'הגנה': 'הגנה', 'קישור': 'קישור', 'התקפה': 'התקפה'}
NUMS = ['', 'ראשון', 'שני', 'שלישי', 'רביעי', 'חמישי', 'שישי', 'שביעי', 'שמיני', 'תשיעי', 'עשירי']


def who(short, squad):
    """Full squad name for a short name like 'ע. ניראון' or 'ברוניניו'."""
    last = short.split('.')[-1].strip()
    for pos, names in squad.items():
        for n in names:
            n = n.strip()
            if n == last or n.endswith(' ' + last) or n.split(' ')[-1] == last:
                return n, POS.get(pos, '')
    return last, ''


def lineup(lines):
    """Starting XI and used subs of TEAM, as [(shirt, short name)], from the report's line-ups."""
    try:
        i = next(k for k in range(len(lines) - 1) if lines[k] == TEAM and lines[k + 1].startswith('מאמן'))
    except StopIteration:
        return text_lineup(lines)
    k = lines.index('מערך המשחק', i) + 2
    start, bench, cur = [], [], None
    cur = start
    while k + 1 < len(lines):
        x = lines[k]
        if x.startswith('ספסל'):
            cur = bench
            k += 1
            continue
        if not x.isdigit():
            break
        cur.append((int(x), lines[k + 1]))
        k += 2
    return start, bench


def text_lineup(lines):
    """Cup reports list line-ups as text: 'מכבי חיפה:' then 'name, name (sub, 46), ...'.
    Returns start and bench as [('', full name)], and keeps each sub's minute in SUB_MIN."""
    SUB_MIN.clear()
    try:
        k = lines.index('הרכבים')
        k = next(j for j in range(k, len(lines) - 1) if lines[j].rstrip(':') == TEAM)
    except (ValueError, StopIteration):
        return [], []
    start, bench = [], []
    for part in re.findall(r'[^,(]+(?:\([^)]*\))?', lines[k + 1].rstrip('.')):
        m = re.match(r'\s*([^(]+?)\s*(?:\((.+?),\s*(\d+)\))?\s*$', part)
        if not m or not m.group(1):
            continue
        start.append(('', m.group(1)))
        if m.group(2):
            bench.append(('', m.group(2).strip()))
            SUB_MIN[m.group(2).strip()] = int(m.group(3))
    return start, bench


SUB_MIN = {}


def sub_minute(lines, surname):
    if surname in SUB_MIN:
        return SUB_MIN[surname]
    for k, x in enumerate(lines):
        if surname in x and any(w in x for w in ('נכנס', 'הכניס', 'החליף', 'במקום')):
            if x.find(surname) < x.find('במקום') or 'במקום' not in x or 'הכניס' in x:
                for j in range(k - 1, max(k - 4, -1), -1):
                    if lines[j].isdigit():
                        return int(lines[j])
    return None


def auto_game(facts, report):
    f = [x for x in facts['fixtures'] if 'hg' in x][-1]
    home = f['home'] == TEAM
    us, them = (f['hg'], f['ag']) if home else (f['ag'], f['hg'])
    opp = f['away'] if home else f['home']
    res = 'W' if us > them else 'L' if us < them else 'D'
    lines = [x.strip() for x in report.split('\n') if x.strip()]
    sq = facts.get('squad', {})
    goals = []
    for g in (facts.get('last') or {}).get('goals', {}).get(TEAM, []):
        g = html.unescape(g)
        # '(39) אזולאי', '(73, פנדל) לוי', '(20, גול עצמי) מוקטו-מוסונדה', cup reports: 'שטייפמן (59)'
        m = re.match(r'\((\d+)(?:,\s*([^)]*))?\)\s*(.+)', g) or re.match(r'(.+?)\s*\((\d+)(?:,\s*([^)]*))?\)\s*$', g)
        if not m:
            continue
        mn, kind, who_ = (m.group(1), m.group(2), m.group(3)) if g.startswith('(') else (m.group(2), m.group(3), m.group(1))
        kind = (kind or '').strip()
        if 'עצמי' in kind:
            goals.append(dict(min=mn, name=f'גול עצמי של {who_.strip()}', assist='', own=True))
        else:
            goals.append(dict(min=mn, name=who(who_, sq)[0] + (' (פנדל)' if 'פנדל' in kind else ''), assist='', pen='פנדל' in kind))
    # who set up each goal, from the live line that names the scorer: '1:3 למכבי חיפה! לוסקי קיבל כדור מאזולאי'
    glines = [x for x in lines if re.match(r'^\d+:\d+ ל' + TEAM + '!', x)]
    for g in goals:
        if g.get('own') or g.get('pen'):
            continue
        sur = g['name'].split(' ')[-1]
        x = next((x for x in glines if sur in x), None)
        if not x:
            continue
        m = (re.search(r'(?:הרמה|מסירה|הגבהה|בישול|כדור עומק|הנחה|מסירת עומק) של ([^\s,.]+(?: [^\s,.]+)?)', x)
             or re.search(r'כדור מ([^\s,.]+)', x)
             or re.search(r'([^\s,.:!]+)(?: המחליף)? (?:הרים|מסר|השאיר ל|בישל|הגביה|הניח ל|שלח את)', x))
        if m:
            c = m.group(1)
            for cand in (c, c.split(' ')[0], c[1:] if c[:1] in 'וה' else c):
                name, pos = who(cand, sq)
                if pos and name != g['name']:
                    g['assist'] = name
                    break
    for g in goals:
        g.pop('own', None), g.pop('pen', None)
    made = {}
    for g in goals:
        if g['assist']:
            made[g['assist']] = made.get(g['assist'], 0) + 1
    scored = {}
    for g in goals:
        scored[g['name'].replace(' (פנדל)', '')] = scored.get(g['name'].replace(' (פנדל)', ''), 0) + 1
    start, bench = lineup(lines)
    ratings = []
    for shirt, short in start + bench:
        name, pos = who(short, sq)
        r = 6 + {'W': .5, 'D': 0, 'L': -.5}[res]
        why = []
        if scored.get(name):
            r += 1.5 * scored[name]
            why.append('כבש' if scored[name] == 1 else f'כבש {scored[name]} שערים')
        if made.get(name):
            r += 1 * made[name]
            why.append('בישל' if made[name] == 1 else f'בישל {made[name]} שערים')
        if pos == 'שוער':
            if them == 0:
                r += 1.5
                why.append('שמר על שער נקי')
            elif them >= 3:
                r -= 1
                why.append(f'ספג {them}')
        elif pos == 'הגנה' and them == 0:
            r += .5
            why.append('חלק מהגנה ששמרה על שער נקי')
        e = dict(n=shirt, name=name, pos=pos or 'שחקן', r=max(4, min(10, round(r * 2) / 2)))
        if (shirt, short) in bench:
            e['pos'] = 'מחליף'
            mnt = sub_minute(lines, short.split('.')[-1].strip())
            if mnt and mnt >= 80:
                continue  # too few minutes to rate
            if mnt:
                e['sub'] = mnt
        e['note'] = ' ו'.join(why) if why else {'W': 'שיחק בניצחון', 'D': 'שיחק בתיקו', 'L': 'שיחק בהפסד'}[res]
        ratings.append(e)
    streak = 0
    for x in reversed([x for x in facts['fixtures'] if 'hg' in x]):
        h = x['home'] == TEAM
        if (x['hg'] if h else x['ag']) > (x['ag'] if h else x['hg']):
            streak += 1
        else:
            break
    headline = (f'ניצחון {NUMS[streak]} ברצף!' if 2 <= streak < len(NUMS) else 'ניצחון!') if res == 'W' else ''
    verb = {'W': 'ניצחה', 'D': 'סיימה בתיקו', 'L': 'הפסידה'}[res]
    sc = f'{min(us, them)}:{max(us, them)}' if res != 'D' else f'{us}:{them}'
    prep = {'W': 'את', 'D': 'מול', 'L': 'ל'}[res]
    story = f'מכבי חיפה {verb} {sc} {prep}{"" if prep == "ל" else " "}{opp}{" בבית" if home else " בחוץ"}.'
    if goals:
        story += ' כבשו: ' + ', '.join(f'{g["name"]} (דקה {g["min"]})' for g in goals) + '.'
    pos = next((r['pos'] for r in facts['table'] if r['team'] == TEAM), None)
    if pos:
        story += f' מכבי חיפה במקום ה־{pos} בטבלה.'
    best = max(ratings, key=lambda r: r['r']) if ratings else None
    final = facts['last'].get('status') == 'הסתיים'
    if not final:
        headline, story = '', 'המשחק עוד לא נגמר. ' + story
    return dict(for_link=facts['last']['link'], final=final, headline=headline, story=story, goals=goals,
                ratings_source='ציון אוטומטי: לפי תוצאה, שערים, בישולים ושער נקי', mvp=best and best['n'],
                ratings=ratings)


def main(out, data=None):
    page = get(f'/team/{TEAM_ID}/{LEAGUE}')
    tok = tokens(page)
    rows, notes = table(tok)
    fx = fixtures(tok, page)
    for f in fx:
        f['comp'] = 'ליגה'
    for cid, cname in CUPS:  # cup games come from their own pages
        try:
            cpage = get(f'/team/{TEAM_ID}/{cid}')
            cfx = fixtures(tokens(cpage), cpage)
        except Exception as e:
            print('cup', cname, 'skipped:', e)
            continue
        for f in cfx:
            f['comp'] = cname
        fx += cfx
    fx.sort(key=lambda f: f['iso'])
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
        stats=stats, coach=coach, squad=sq, last=last, league=league(rows))
    json.dump(facts, open(f'{out}/facts.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    open(f'{out}/match.txt', 'w', encoding='utf-8').write(report)
    print(f'table {len(rows)} rows, fixtures {len(fx)} ({len(played)} played), last: {last and last["title"]}')
    if data:
        if len(rows) != 14 or not played or not last:
            sys.exit('facts look wrong, data.json not changed')
        try:
            old = json.load(open(data, encoding='utf-8'))
        except Exception:
            old = {}
        og = old.get('game') or {}
        # keep a game already written for this match, unless it was built while the match was still on
        # automatic games are rebuilt on every run, so later runs pick up a fuller report
        auto = og.get('auto') or (og.get('ratings_source') or '').startswith(('ציון אוטומטי', 'ציונים של כתבי ONE'))
        keep = og.get('for_link') == last['link'] and og.get('final', True) and not auto
        game = og if keep else with_one(auto_game(facts, report), played[-1])
        json.dump(dict(facts, game=game), open(data, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        print('game:', 'kept' if keep else 'new automatic')


def with_one(game, fx):
    """Use the ratings of ONE's reporters when ONE has them; otherwise keep the automatic ones."""
    game['auto'] = True
    try:
        import importlib.util, os
        spec = importlib.util.spec_from_file_location('one', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'one.py'))
        one = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(one)
        got = one.game_ratings(fx['date'])
    except Exception as e:
        print('ONE ratings skipped:', e)
        return game
    rated = [p for p in (got or {}).get('players', []) if p['r'] is not None]
    if len(rated) < 7:
        print('ONE ratings: not there yet')
        return game
    used = set()
    for e in game['ratings']:
        best, sc = None, 0
        for p in got['players']:
            if p['one'] in used:
                continue
            v = one.similar(e['name'], p['name']) + (0.3 if e.get('n') not in ('', None) and e.get('n') == p.get('shirt') else 0)
            if v > sc:
                best, sc = p, v
        if not best or sc < 0.75:
            e['r'] = None
            continue
        used.add(best['one'])
        if best['r'] is None:
            e['r'] = None  # ONE rates the players who played enough; the rest get no grade
        else:
            e['auto_r'] = e['r']  # breaks ties for player of the match
            e['r'] = best['r']
            if best['text']:
                e['note'] = best['text']
        if e.get('n') in ('', None) and best.get('shirt'):
            e['n'] = best['shirt']
    game['ratings'] = [e for e in game['ratings'] if e['r'] is not None] + [e for e in game['ratings'] if e['r'] is None]
    good = [e for e in game['ratings'] if e['r'] is not None]
    if good:
        game['mvp'] = max(good, key=lambda e: (e['r'], e.get('auto_r', 0)))['n']
    game['ratings_source'] = 'ציונים של כתבי ONE · מחליפים שלא קיבלו ציון מופיעים בלי ציון'
    game['one'] = got['match']
    if got.get('formation'):
        game['formation'] = got['formation']
    print(f'ONE ratings: {len(good)} players')
    return game


def due(data, now=None):
    """For the half-hourly runs: is a game just over, so the result and ratings need fetching?
    True from 1h45m after kick-off to 4h30m after it (a few samples of the ratings),
    and up to 8h after it while the result is still missing."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    d = json.load(open(data, encoding='utf-8'))
    for f in d.get('fixtures', []):
        mins = (now - datetime.datetime.fromisoformat(f['iso'])).total_seconds() / 60
        if 105 <= mins <= 270 or (270 < mins <= 480 and 'hg' not in f):
            return True
    return False


def plan(data, now=None):
    """For the game-day watcher: 'now' when a game has just ended, else the seconds until the
    next game's result is due (if that is within 20 hours), else 'none'."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    if due(data, now):
        return 'now'
    d = json.load(open(data, encoding='utf-8'))
    waits = [(datetime.datetime.fromisoformat(f['iso']) - now).total_seconds() + 105 * 60
             for f in d.get('fixtures', []) if 'hg' not in f]
    waits = [w for w in waits if 0 < w <= 20 * 3600]
    return str(int(min(waits)) + 30) if waits else 'none'


if __name__ == '__main__':
    if sys.argv[1:2] == ['--plan']:
        print(plan(sys.argv[2]))
        sys.exit(0)
    if sys.argv[1:2] == ['--due']:  # exit 0 when a game has just ended
        sys.exit(0 if due(sys.argv[2]) else 1)
    main(sys.argv[1] if len(sys.argv) > 1 else '.', sys.argv[2] if len(sys.argv) > 2 else None)
