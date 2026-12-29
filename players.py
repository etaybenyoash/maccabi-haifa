#!/usr/bin/env python3
"""Player and team cards for the app, from Walla Sport.

Usage: python3 -I players.py players.json data.json

Players: every Maccabi Haifa squad player (profile + every season Walla lists = career),
and the other players the app shows in the league rankings (profile + this season).
Teams: every team in the table (coach, stadium, titles, squad, recent games).
Seasons that are over never change, so they are kept from the last players.json and
only this season's pages are fetched again.
"""
import concurrent.futures as cf, datetime, html, json, re, sys, time
import importlib.util, os

spec = importlib.util.spec_from_file_location('u', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'update.py'))
u = importlib.util.module_from_spec(spec)
spec.loader.exec_module(u)

SEASON = '2026/27'
STATS = {'שערים': 'g', 'בישולים': 'a', 'צהובים': 'y', 'אדומים': 'r', 'הוחלף': 'off',
         'הופעות כמחליף': 'sub', 'הופעות בהרכב': 'start', 'דקות משחק': 'min'}


def get(path, tries=3):
    for k in range(tries):
        try:
            return u.get(path)
        except Exception:
            if k == tries - 1:
                raise
            time.sleep(2 + 3 * k)


def text(s):
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', s))).strip()


def comp_name(s):
    s = s.replace('טבלת ', '').replace(' Winner', '').replace('Winner ', '').replace('ליגת העל בכדורגל', 'ליגת העל')
    return re.sub(r'\s+', ' ', s).replace('ליגת העל -', 'ליגת העל').strip()


def profile(pid):
    page = get(f'/entity/{pid}?r=1')
    tok = u.tokens(page)
    name = tok[0].split(' - ')[0].strip()
    p = dict(id=pid, name=name)
    if 'תאריך לידה:' in tok:
        i = tok.index('תאריך לידה:')
        try:
            d, m, y = int(tok[i + 1]), int(tok[i + 3]), int(tok[i + 5])
            p['born'] = f'{y:04d}-{m:02d}-{d:02d}'
        except (ValueError, IndexError):
            pass
    if 'תפקיד:' in tok:
        i = tok.index('תפקיד:')
        p['pos'] = tok[i + 1]
        if tok[i - 1] == ',':
            p['team'] = tok[i - 2]
    leagues = []
    for lid, inner in re.findall(r'href="/entity/%s/(\d+)"[^>]*>(.*?)</a>' % pid, page, flags=re.S):
        t = text(inner)
        if ',' in t:
            team, comp = t.split(',', 1)
            leagues.append(dict(lid=int(lid), team=team.strip(), comp=comp_name(comp)))
    p['leagues'] = leagues
    return p


def season(pid, lid):
    tok = u.tokens(get(f'/entity/{pid}/{lid}?r=1'))
    if 'סטטיסטיקות אישיות' not in tok:
        return {}
    i = tok.index('סטטיסטיקות אישיות')
    out = {}
    for k in range(i, min(i + 40, len(tok) - 1)):
        if tok[k] in STATS and tok[k + 1].isdigit():
            out[STATS[tok[k]]] = int(tok[k + 1])
        if tok[k].startswith('כתבות בנושא'):
            break
    return out


def entity_links(page, lid=None):
    """(id, name) pairs of player links on a Walla page."""
    pat = r'href="/entity/(\d+)%s"[^>]*>(.*?)</a>' % (f'/{lid}' if lid else '')
    return [(int(i), text(t)) for i, t in re.findall(pat, page, flags=re.S)]


def team_ids(page):
    out = {}
    for tid, inner in re.findall(r'href="/team/(\d+)/%d"[^>]*>(.*?)</a>' % u.LEAGUE, page, flags=re.S):
        n = text(inner)
        if n and not n[0].isdigit():
            out.setdefault(n, int(tid))
    return out


def titles(tok):
    i = next((k for k, x in enumerate(tok) if x.endswith('(מאז קום המדינה)')), None)
    if i is None:
        return [], ''
    out, cur, stadium = [], None, ''
    for x in tok[i:]:
        if x.startswith('אצטדיון'):
            stadium = x
            break
        if re.match(r'^\d{4}/\d{2}$', x):
            if cur:
                cur['years'].append(x)
        else:
            cur = dict(name=x.replace(' (מאז קום המדינה)', ''), years=[])
            out.append(cur)
    return [dict(name=t['name'], n=len(t['years']), last=t['years'][-1]) for t in out if t['years']], stadium


def team_card(name, tid, old):
    page = get(f'/team/{tid}/{u.LEAGUE}')
    tok = u.tokens(page)
    card = dict(id=tid, name=name)
    try:
        card['coach'], groups = u.squad(tok)
    except Exception:
        groups = {}
    ids = dict((n, i) for i, n in entity_links(page))
    card['squad'] = {u.POS.get(g, g): [dict(name=n, id=ids.get(n)) for n in names] for g, names in groups.items()}
    try:
        fx = u.fixtures(tok, page)
    except Exception:
        fx = []
    games = []
    for f in fx:
        if 'hg' not in f:
            continue
        home = f['home'] == name
        games.append(dict(date=f['date'], opp=f['away'] if home else f['home'], home=home,
                          us=f['hg'] if home else f['ag'], them=f['ag'] if home else f['hg']))
    card['recent'] = games[-5:]
    nxt = [f for f in fx if 'hg' not in f]
    if nxt:
        f = nxt[0]
        card['next'] = dict(date=f['date'], time=f['time'], opp=f['away'] if f['home'] == name else f['home'], home=f['home'] == name)
    # titles and stadium hardly change: fetch them once a week
    if old.get('titles_at', '') > (datetime.date.today() - datetime.timedelta(days=7)).isoformat():
        card.update(titles=old.get('titles', []), stadium=old.get('stadium', ''), titles_at=old['titles_at'])
    else:
        card['titles'], card['stadium'] = titles(u.tokens(get(f'/team/{tid}')))
        card['titles_at'] = datetime.date.today().isoformat()
    return card


def main(out, data):
    try:
        old = json.load(open(out, encoding='utf-8'))
    except Exception:
        old = {}
    oldp = {int(k): v for k, v in old.get('players', {}).items()}
    D = json.load(open(data, encoding='utf-8'))

    page = get(f'/team/{u.TEAM_ID}/{u.LEAGUE}')
    tids = team_ids(page)
    # which players get a card: the whole Haifa squad (full career) ...
    full = {i for i, n in entity_links(page)}
    # ... and the players the app lists in its league rankings (this season only)
    shown = set()
    for n in (3, 4, 7, 8):
        try:
            sp = get(f'/stats?leagueId={u.LEAGUE}&stat={n}')
        except Exception:
            continue
        links = entity_links(sp, u.LEAGUE)
        shown.update(i for i, _ in links[:12])
    shown -= full

    def build(pid):
        prev = oldp.get(pid, {})
        p = profile(pid)
        if p.get('team') and p['team'] != u.TEAM and pid in full:
            full.discard(pid)  # a link on our page that is not our player (the coach of another team etc.)
        cached = {s['lid']: s for s in prev.get('seasons', [])}
        seasons = []
        for lg in p.pop('leagues'):
            now = SEASON in lg['comp']
            if not now and pid not in full:
                continue
            if not now and lg['lid'] in cached:
                seasons.append(cached[lg['lid']])
                continue
            try:
                st = season(pid, lg['lid'])
            except Exception:
                st = cached.get(lg['lid'], {})
            seasons.append(dict(lg, **{k: v for k, v in st.items() if k in STATS.values()}))
        p['seasons'] = [s for s in seasons if any(s.get(k) for k in ('start', 'sub', 'min', 'g', 'a'))]
        return p

    players, errors = {}, 0
    with cf.ThreadPoolExecutor(4) as ex:
        for pid, fut in [(pid, ex.submit(build, pid)) for pid in sorted(full | shown)]:
            try:
                p = fut.result()
                if p.get('pos') == 'מאמן':
                    continue
                players[pid] = p
            except Exception as e:
                errors += 1
                if pid in oldp:
                    players[pid] = oldp[pid]
    oldt = old.get('teams', {})
    teams = {}
    for row in D.get('table', []):
        n = row['team']
        if n not in tids:
            continue
        try:
            teams[n] = team_card(n, tids[n], oldt.get(n, {}))
        except Exception as e:
            errors += 1
            if n in oldt:
                teams[n] = oldt[n]
    # name lookups for the app: "team|name" and plain name (Haifa first)
    index = {}
    for pid, p in sorted(players.items(), key=lambda kv: kv[1].get('team') != u.TEAM):
        index.setdefault(f"{p.get('team', '')}|{p['name']}", pid)
        index.setdefault(p['name'], pid)
    res = dict(season=SEASON, updated=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='minutes'),
               players={str(k): v for k, v in players.items()}, index=index, teams=teams)
    if len(players) < 15 or len(teams) < 10:
        sys.exit(f'too little data ({len(players)} players, {len(teams)} teams), {out} not changed')
    json.dump(res, open(out, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print(f'{len(players)} players ({len(full)} Haifa), {len(teams)} teams, {errors} errors')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
