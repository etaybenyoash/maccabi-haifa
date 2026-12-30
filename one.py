#!/usr/bin/env python3
"""Data from ONE (www.one.co.il), the app's main source; Walla stays the fallback.

Usage: python3 -I one.py one.json players.json
  Writes one.json: team logos, and for every player who has a Walla card (players.json)
  his ONE details (photo, height, weight, country, foot, market value, contract) and
  ONE/Opta season statistics. If ONE does not answer, one.json is left as it was and the
  app keeps showing Walla's data.

update.py also calls game_ratings() to use the ratings of ONE's reporters for the last game.
"""
import datetime, difflib, json, re, sys, time, urllib.request, zoneinfo
import concurrent.futures as cf

BASE = 'https://www.one.co.il/JSON/v6/'
HAIFA = 4          # Maccabi Haifa's team id at ONE
LEAGUE = 1         # Ligat Ha'Al at ONE
IL = zoneinfo.ZoneInfo('Asia/Jerusalem')
ABBR = {'ת"א': 'תל אביב', 'ב"ש': 'באר שבע', 'פ"ת': 'פתח תקוה', 'ק"ש': 'קרית שמונה',
        'ר"ג': 'רמת גן', 'י-ם': 'ירושלים', 'ק"ג': 'קרית גת'}
FOOT = {1: 'שמאל', 2: 'ימין', 3: 'שתי הרגליים'}


def get(path, tries=3):
    for k in range(tries):
        try:
            req = urllib.request.Request(BASE + path, headers={'User-Agent': 'Mozilla/5.0 (maccabi-kids-tracker)'})
            with urllib.request.urlopen(req, timeout=40) as r:
                return json.loads(r.read().decode('utf-8'))['Data']
        except Exception:
            if k == tries - 1:
                raise
            time.sleep(2 + 3 * k)


def team_name(n):
    """ONE's short team names to Walla's: 'מכבי ת"א' -> 'מכבי תל אביב'."""
    for a, b in ABBR.items():
        n = n.replace(a, b)
    return n.strip()


def norm(n):
    """Loose form of a Hebrew name, for matching spellings like נעם/נועם, בטאיי/בטאי."""
    n = re.sub(r"[\"'`׳״\-.]", '', n or '')
    n = n.replace('וו', 'ו').replace('יי', 'י')
    return re.sub(r'\s+', ' ', n).strip()


def similar(a, b):
    a, b = norm(a), norm(b)
    if a == b:
        return 1.0
    sa, sb = a.split(' ')[-1], b.split(' ')[-1]
    return difflib.SequenceMatcher(None, a, b).ratio() + (0.15 if sa == sb else 0)


def day(epoch):
    return datetime.datetime.fromtimestamp(epoch, IL).date().isoformat() if epoch and epoch > 0 else ''


def img(o):
    return ((o or {}).get('Image') or {}).get('URL') or ''


def person(p):
    out = dict(one=p['ID'], name=p['Name']['Main'], img=img(p), born=day(p.get('Birthday')))
    if p.get('Height', 0) > 140:
        out['height'] = p['Height']
    if p.get('Weight', 0) > 40:
        out['weight'] = p['Weight']
    c = p.get('Country') or {}
    if c.get('Name', {}).get('Main'):
        out['country'] = c['Name']['Main']
    if p.get('NationalLogo'):
        out['flag'] = p['NationalLogo']
    if p.get('PreferredFoot') in FOOT:
        out['foot'] = FOOT[p['PreferredFoot']]
    if p.get('MarketValue', 0) > 0:
        out['value'] = p['MarketValue']
    if p.get('ContractUntil', 0) > 0:
        out['contract'] = datetime.datetime.fromtimestamp(p['ContractUntil'], IL).strftime('%m/%Y')
    return out


def season_stats(pid):
    """ONE/Opta statistics of this season's league: [[title, value], ...]."""
    for lg in get(f'Player/{pid}/Statistics/').get('Statistics', []):
        if lg.get('ID') != LEAGUE:
            continue
        for row in lg.get('Players', []):
            return [[s['Title'], s['ValueToDisplay']] for s in sorted(row.get('Stat', []), key=lambda s: s.get('Order', 0))]
    return []


def match_players(walla, ones):
    """Walla player id -> ONE person, by birth date and name (birth date alone is not enough)."""
    out = {}
    for wid, w in walla.items():
        best, score = None, 0
        for o in ones:
            sc = similar(w['name'], o['name'])
            same_team = team_name(o.get('team', '')) == w.get('team')
            if w.get('born') and o.get('born'):
                gap = abs((datetime.date.fromisoformat(w['born']) - datetime.date.fromisoformat(o['born'])).days)
                sc += 0.6 if gap <= 1 else -0.6  # ONE's dates are sometimes a day early
            if same_team:
                sc += 0.2
            if same_team and norm(w['name']) == norm(o['name']):
                sc = max(sc, 2)  # same name in the same team: one of the sites has a wrong birth date
            if sc > score:
                best, score = o, sc
        if best and score >= 1.2:
            out[wid] = best
    return out


def build(out, players_file):
    walla = json.load(open(players_file, encoding='utf-8'))
    league = get(f'League/{LEAGUE}/Info/')['League']
    teams, ones = {}, []
    for t in league['Teams']:
        name = team_name(t['Name']['Main'])
        teams[name] = dict(one=t['ID'], logo=img(t))
    with cf.ThreadPoolExecutor(4) as ex:
        infos = list(ex.map(lambda t: (t, get(f"Team/{t['ID']}/Info/")['Team']), league['Teams']))
    for t, info in infos:
        for p in info.get('Squad', []):
            ones.append(dict(person(p), team=t['Name']['Main']))
    matched = match_players(walla['players'], ones)
    with cf.ThreadPoolExecutor(4) as ex:
        stats = dict(zip(matched, ex.map(lambda o: _safe(season_stats, o['one']), matched.values())))
    players = {}
    for wid, o in matched.items():
        o = {k: v for k, v in o.items() if k != 'team'}
        if stats.get(wid):
            o['stats'] = stats[wid]
        players[wid] = o
    res = dict(updated=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='minutes'),
               haifa=HAIFA, teams=teams, players=players)
    if len(teams) < 10 or len(players) < 15:
        sys.exit(f'ONE gave too little ({len(teams)} teams, {len(players)} players), {out} not changed')
    json.dump(res, open(out, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print(f'ONE: {len(teams)} teams, {len(players)} of {len(walla["players"])} players matched, '
          f'{sum(1 for p in players.values() if p.get("stats"))} with stats')


def _safe(f, *a):
    try:
        return f(*a)
    except Exception:
        return None


def game_ratings(date):
    """Ratings by ONE's reporters for Maccabi Haifa's game on date (dd/mm/yyyy), or None.
    Returns dict(match=id, formation, players=[{name, one, shirt, r, text, starter, sub_min}])."""
    d = datetime.datetime.strptime(date, '%d/%m/%Y').date()
    data = get(f'Team/{HAIFA}/Matches/')
    mid = None
    for lg in data.get('Leagues', []):
        for m in lg.get('Matches', []):
            if day(m.get('DateStartEpoch')) == d.isoformat() and HAIFA in (m['Home'].get('ID'), m['Away'].get('ID')):
                mid = m['ID']
    if not mid:
        return None
    live = get(f'Live/Matches/{mid}/Update/')['Live']
    for lg in live.get('Leagues', []):
        for m in lg.get('Matches', []):
            if m.get('ID') != mid:
                continue
            side = m['Home'] if m['Home'].get('ID') == HAIFA else m['Away']
            ps = []
            for grp, starter in (('FieldPlayers', True), ('SubstitutePlayers', False)):
                for p in side.get(grp) or []:
                    ed = ((p.get('Meta') or {}).get('Editor') or {})
                    r = p.get('Rating')
                    try:
                        r = float(r) if r not in (None, '', '0', 0) else None
                    except ValueError:
                        r = None
                    if ed.get('Grade'):
                        r = float(ed['Grade'])
                    sub = [i.get('Minute') for i in (p.get('Incidents') or []) if i.get('Type') == 109]
                    ps.append(dict(name=p['Name']['Main'], one=p['ID'], shirt=p.get('Shirt'), r=r,
                                   text=(ed.get('Text') or '').strip(), starter=starter, sub_min=sub[0] if sub else None))
            return dict(match=mid, formation=side.get('Formation'), players=ps)
    return None


if __name__ == '__main__':
    build(sys.argv[1], sys.argv[2])
