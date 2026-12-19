# 공모주 달력 데이터 만들기: 38커뮤니케이션 페이지를 읽어 data.js 생성
# 사용: python build.py --fetch   (새로 받아오기)   /  python build.py  (raw 폴더 캐시 사용)
import re, html, json, sys, os, datetime, subprocess

ROOT = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(ROOT, 'raw')
BASE = 'https://www.38.co.kr/html/fund/'


def get(url, path, fetch):
    if fetch or not os.path.exists(path):
        # 38.co.kr 은 오래된 TLS라 파이썬 ssl이 거절함 -> curl 사용
        data = subprocess.run(['curl', '-s', '-A', 'Mozilla/5.0', url], capture_output=True, timeout=30,
                              check=True).stdout.decode('euc-kr', 'ignore')
        os.makedirs(RAW, exist_ok=True)
        open(path, 'w', encoding='utf-8').write(data)
    return open(path, encoding='utf-8').read()


def cells(t):
    out = [re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', c))).strip()
           for c in re.findall(r'<td[^>]*>(.*?)</td>', t, re.S)]
    return [c for c in out if c and len(c) < 400]


def after(cs, key, n=1):
    try:
        i = cs.index(key)
    except ValueError:
        return None
    return cs[i + 1] if n == 1 else cs[i + 1:i + 1 + n]


def num(s):
    if s is None:
        return None
    m = re.search(r'-?[\d,]+(\.\d+)?', s.replace(' ', ''))
    return float(m.group(0).replace(',', '')) if m else None


def d(s):  # '2027.01.26 ~ 2027.01.27' -> ['2027-01-26','2027-01-27']
    return [x.replace('.', '-') for x in re.findall(r'\d{4}\.\d\d\.\d\d', s or '')]


def rows(t):
    """재무비율 표: 라벨 -> 최근 연도 값(첫 칸)"""
    out = {}
    for label in ['부채비율', '유동비율', '자기자본수익률', '영업이익률', '매출액증가율']:
        m = re.search(r'>\s*' + label + r'\s*</td>(.*?)</tr>', t, re.S)
        if m:
            vals = re.findall(r'<td[^>]*>\s*([-\d,\.]+)\s*%', m.group(1))
            if vals:
                out[label] = float(vals[0].replace(',', ''))
    return out


# ---- 점수: 100점 만점, 항목마다 이유를 한 줄로 ----
def score(c):
    if '스팩' in c['name']:
        return None, [['스팩(SPAC)', '-', '다른 회사와 합병하려고 만든 빈 회사라 재무 점수를 매기지 않아요. 보통 공모가 2,000원 근처에서 움직여요.']]
    items, total = [], 0
    rev, net = c['rev'], c['net']
    # 1) 돈을 버는가 (30)
    if rev and net is not None:
        m = net / rev * 100
        p = 30 if m >= 10 else 22 if m >= 5 else 15 if m > 0 else 3
        items.append(['이익', p, f'매출 100원에 순이익 {m:.0f}원' + (' (적자)' if net < 0 else '')])
    else:
        p = 10; items.append(['이익', p, '자료 없음'])
    total += p
    r = c['ratio']
    # 2) 크고 있는가 (20)
    g = r.get('매출액증가율')
    if g is None:
        p = 10; items.append(['성장', p, '자료 없음 (중간 점수)'])
    else:
        p = 20 if g >= 20 else 15 if g >= 5 else 8 if g >= 0 else 3
        items.append(['성장', p, f'작년 매출 {g:+.0f}%'])
    total += p
    # 3) 빚이 적은가 (20)
    db = r.get('부채비율')
    if db is None:
        p = 10; items.append(['안정', p, '자료 없음 (중간 점수)'])
    else:
        p = 20 if 0 < db < 100 else 12 if 0 < db < 200 else 4
        items.append(['안정', p, f'부채비율 {db:.0f}%' + (' (자본잠식이거나 계산 불가)' if db <= 0 else '')])
    total += p
    # 4) 기관 반응 (30)
    k = c['inst']
    if k is None:
        p = 15; items.append(['기관반응', p, '수요예측 전이라 아직 몰라요 (중간 점수)'])
    else:
        p = 27 if k >= 500 else 20 if k >= 200 else 12 if k >= 50 else 4
        lock = c['lock'] or 0
        if lock >= 5: p = min(30, p + 3)
        items.append(['기관반응', p, f'기관 경쟁률 {k:,.0f} : 1, 의무보유 {lock:.1f}%'])
    total += p
    return total, items


# 업종 분위기: 2026-12-19 기준 기사 요약 (자동이 아님, 바뀌면 손으로 고치기)
MOOD = {
    'AI': ('보통', 'AI 소프트웨어주는 12월 중순 소폭 강세. 최근 상장한 AI 회사는 다비오 첫날 +51%, 래블업 0%로 엇갈림.'),
    '전지': ('흐림', 'ESS(전기 저장장치) 수요는 늘지만 전기차 수요 둔화·수익성 걱정이 함께 있음.'),
    '전력': ('맑음', 'ESS·연료전지 발전 수요가 늘어나는 쪽. 전력 설비주는 올해 관심이 많았음.'),
    '식품': ('보통', '먹거리는 경기를 덜 타는 업종. 큰 호재도 큰 악재도 없는 편.'),
    '광학': ('보통', '안경·렌즈는 꾸준한 업종. 급하게 오르는 테마는 아님.'),
    '핀테크': ('보통', '해외송금·결제 핀테크는 성장 중이지만 경쟁이 치열함.'),
    '플랜트': ('보통', '대형 공모(약 2천억원). 연말 수요예측 부진으로 1월로 미뤄진 이력.'),
    '수소': ('보통', '수소연료전지 소재. 정책 기대는 있으나 실적 확인이 더 필요한 분야.'),
    '스팩': ('-', '합병 대상이 정해지기 전까지는 업종이 없음.'),
}
KIND = {'제논': 'AI', '인터엑스': 'AI', '다비오': 'AI', '데스틴파워': '전력', '엠디에스코리아': '식품',
        '피지티': '전지', '씨아이에스케미칼': '전지', '태석광학': '광학', '이나인페이': '핀테크',
        '범한메카텍': '플랜트', '제이앤티지': '수소'}
# 한 줄 소개: 사업현황이 없는 회사는 기사 내용으로 채움
INTRO = {'태석광학': '안경 렌즈를 만드는 회사', '이나인페이': '해외송금 핀테크(앱으로 외국에 돈 보내기) 회사',
         '범한메카텍': '공장·발전소용 압력용기·열교환기를 만드는 회사 (옛 두산메카텍)',
         '제이앤티지': '수소연료전지에 들어가는 탄소 소재(기체확산층)를 만드는 회사',
         'BNK스팩4호': '나중에 다른 회사와 합치려고 만든 회사(스팩)'}


def intro(t):
    m = re.search(r'1\.사업현황(.*?)2\.', re.sub(r'<[^>]+>', ' ', t), re.S)
    if not m:
        return None
    s = re.sub(r'\s+', ' ', html.unescape(m.group(1))).strip(' -')
    s = re.split(r'(?<=니다)\.', s)[0]
    s = re.sub(r'^당사는\s*', '', s)
    return s[:120] + ('…' if len(s) > 120 else '')


def main(fetch):
    lst = get(BASE + 'index.htm?o=k', os.path.join(RAW, 'k.html'), fetch)
    nw = get(BASE + 'index.htm?o=nw', os.path.join(RAW, 'nw.html'), fetch)
    kst = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).date()  # 서버가 외국 시간이어도 한국 날짜로
    today = kst.isoformat()
    # 신규상장 결과(최근 상장 회사 성적) -> 시장 분위기
    recent = []
    for r in re.findall(r'<tr[^>]*>(.*?)</tr>', nw, re.S):
        cs = [c for c in (re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', '', x))).strip()
                          for x in re.findall(r'<td[^>]*>(.*?)</td>', r, re.S)) if c]
        if len(cs) >= 6 and re.match(r'\d{4}/\d\d/\d\d$', cs[1]) and len(cs) >= 9 and num(cs[7]) is not None and '스팩' not in cs[0]:
            # 칸: 기업명|상장일|현재가|전일비|공모가|공모가대비(현재)|시초가|시초/공모|첫날종가
            recent.append({'name': cs[0], 'date': cs[1].replace('/', '-'), 'ret': num(cs[7]), 'now': num(cs[5])})
    # 청약 목록: 끝나지 않은(청약 예정 또는 상장 전) 회사만
    out = []
    for r in re.findall(r'<tr[^>]*>(.*?)</tr>', lst, re.S):
        m = re.search(r'o=v&amp;no=(\d+)&amp;l=', r)
        if not m:
            continue
        no = m.group(1)
        dm = re.search(r'(\d{4})\.(\d\d)\.\d\d~(\d\d)\.(\d\d)', r)
        if dm:  # 청약 끝난 지 25일 넘은 회사는 이미 상장했으니 건너뜀
            y = int(dm.group(1)) + (1 if dm.group(3) < dm.group(2) else 0)
            if datetime.date(y, int(dm.group(3)), int(dm.group(4))) < kst - datetime.timedelta(days=25):
                continue
        t = get(BASE + '?o=v&no=' + no, os.path.join(RAW, f'd{no}.html'), fetch)
        cs = cells(t)
        name = after(cs, '종목명')
        sched = {k: d(after(cs, k)) for k in ['수요예측일', '공모청약일', '환불일', '상장일']}
        sub = sched['공모청약일']
        if not sub:
            continue
        listing = (sched['상장일'] or [None])[0]
        if (listing or sub[-1]) < today:
            continue  # 이미 상장 끝난 회사
        short = re.sub(r'\(.*?\)', '', name)
        inst = after(cs, '수요예측결과 기관경쟁률')
        c = {
            'no': no, 'name': name, 'short': short, 'market': after(cs, '시장구분'), 'sector': after(cs, '업종'),
            'intro': intro(t) or INTRO.get(short, ''),
            'rev': num(after(cs, '매출액')), 'pretax': num(after(cs, '법인세비용차감전 계속사업이익')),
            'net': num(after(cs, '순이익')), 'band': after(cs, '희망공모가액'), 'fixed': num(after(cs, '확정공모가')) or None,
            'amount': num(after(cs, '공모금액')), 'broker': after(cs, '주간사'),
            'demand': sched['수요예측일'], 'sub': sub, 'refund': (sched['환불일'] or [None])[0], 'listing': listing,
            'inst': num(inst) if inst and re.match(r'^[\d,\.]+', inst) else None, 'lock': num(after(cs, '의무보유확약')),
            'ratio': rows(t), 'url': BASE + '?o=v&no=' + no,
        }
        if c['inst'] is not None and c['inst'] == 0:
            c['inst'] = None
        c['score'], c['items'] = score(c)
        k = KIND.get(short, '스팩' if '스팩' in name else None)
        c['mood'] = MOOD.get(k, ('-', '업종 정보 확인 중'))
        out.append(c)
    out.sort(key=lambda c: c['sub'][0])
    js = 'window.IPO = ' + json.dumps({'updated': today, 'list': out, 'recent': recent[:10]}, ensure_ascii=False, indent=1) + ';\n'
    open(os.path.join(ROOT, 'data.js'), 'w', encoding='utf-8').write(js)
    return out


if __name__ == '__main__':
    res = main('--fetch' in sys.argv)
    for c in res:
        print(c['sub'][0], c['short'], c['score'], c['listing'], c['inst'], c['ratio'], c['intro'][:30])
    # 자체 점검
    assert res and all(c['sub'] for c in res), '청약 일정이 비었음'
    assert all(c['score'] is None or 0 <= c['score'] <= 100 for c in res)
    print('OK', len(res))
