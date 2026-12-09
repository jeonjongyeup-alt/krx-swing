import json,re,subprocess,math

s=open('data.js',encoding='utf-8').read()
m=re.search(r'=\s*(\{.*)',s,re.S)
D=json.loads(m.group(1).rstrip().rstrip(';'))

codes=['079160','003490','013580','280360','002790','024110','003690','005440']
raw=subprocess.run(['curl','-s','-A','Mozilla/5.0','https://polling.finance.naver.com/api/realtime/domestic/stock/'+','.join(codes)],capture_output=True,text=True).stdout
Q={x['itemCode']:x for x in json.loads(raw)['datas']}
asof=Q['079160']['localTradedAt'][:16]   # 2026-12-09T12:2X
asof_s=asof[:10]+' '+asof[11:16]

num=lambda v: int(str(v).replace(',','').replace('+',''))
notes={
 ('A','079160'):"5,400~5,600원 박스 유지, 거래대금 {val} — A·B 중복, 방향성 없음",
 ('B','079160'):"5,400~5,600원 박스 유지, 거래대금 {val} — A·B 중복, 방향성 없음",
 ('A','003490'):"30,850~31,600원. 업종(운송·창고 +2.1%)과 달리 -1%대 — 거래대금 {val}로 가장 활발",
 ('A','013580'):"시가 30,900원·고점 31,000원 뒤 29,450원까지 밀림 — 12/8 +5.1% 급등분 되돌림",
 ('A','280360'):"장중 151,100원(+7.1%)까지 급등 뒤 목표 154,000원까지 4.8% 남은 자리 — 거래대금 {val}로 얇아 변동성 큼",
 ('A','002790'):"28,800~29,800원 — 09:39(28,800원 저점)보다 회복, 기준가 부근 보합",
 ('B','024110'):"19,120~19,500원 강보합 — IBK연금보험·KDB생명 합병 보도에도 차분",
 ('B','003690'):"12,620~12,920원 — 12/8 +4.0% 뒤 숨 고르기, 거래대금 {val}",
 ('B','005440'):"고점 13,320원(+3.0%) 뒤 12,600원까지 반락 — 12/7 기준가 대비로는 여전히 목표 12,529원 위(+11%대), 기준일이 12/7이라 생긴 표시",
}
rows=[]
for tr in ('A','B'):
    for p in D['tracks'][tr]['picks']:
        c=p['code']; q=Q[c]
        base=int(p['close']); price=num(q['closePrice']); ret=float(q['fluctuationsRatio'])
        hi=num(q['highPrice']); lo=num(q['lowPrice'])
        goal=int(p['target']); stop=int(p['stop'] if tr=='A' else p['stop7'])
        baseRet=round((price/base-1)*100,2)
        if price>=goal: state='목표 도달(+10%)'
        elif price<=stop: state='손절 터치(-7%)' if tr=='B' else '손절 터치(-5%)'
        elif ret>=7: state='급등(+7%)'
        elif ret<=-7: state='급락(-7%)'
        else: state='정상 범위'
        rows.append({"code":c,"name":p['name'],"track":tr,"base":base,"price":price,"ret":ret,
                     "baseRet":baseRet,"dayHigh":hi,"dayLow":lo,"goal":goal,"stop":stop,
                     "state":state,"note":notes[(tr,c)].format(val=q['accumulatedTradingValue'])})

payload={"intraday":{"asOf":asof_s,"date":asof_s[:10],
        "label":f"12/9(수) {asof_s[11:16]} 장중","status":"open",
        "note":"장중 현재가는 지연 시세일 수 있습니다. 네이버 금융 실시간 조회.","rows":rows}}

# commonIssues: 기존 유지 + 신규 1건 선두 추가
common=[{"date":"2026-12-09","time":asof_s[11:16],"cat":"수급","impact":"참고",
  "title":"코스피 -0.9%대인데 상승 종목이 더 많아 — 반도체 투톱이 지수만 끌어내리는 차별화 장세",
  "summary":"11:53 코스피 5,273.27(-1.03%)로 낙폭이 다시 커졌지만 개인 +3,438억 순매수 속 외국인 -4,694억·기관 -2,865억으로 수급은 09:39와 같은 구도입니다. 삼성전자·SK하이닉스가 2%대 하락해 지수를 누른 반면 코스피 상승 종목(530여 개)이 하락(340여 개)보다 많고, 코스닥은 장 초 -1.1%에서 727.88(-0.23%)까지 낙폭을 줄였습니다(이차전지·로봇 강세). 지수보다 개별 종목 장세라 오늘 추천 종목 판단은 업종·수급 위주로 보는 게 낫습니다."}]
payload["commonIssues"]=common+ (D.get('commonIssues') if isinstance(D.get('commonIssues'),list) else D.get('commonIssues',{}).get('items',[]))

# Track B picks 전체 복사 + issues 추가 (배열은 통째 교체되므로 전체 객체 필요)
newissuesB={
 "024110":[{"date":"2026-12-09","time":"11:09","cat":"공시·M&A","impact":"참고",
   "title":"IBK연금보험·KDB생명 합병 유력 검토 — 기업은행이 합병 후 경영권 확보(한국경제 단독)",
   "summary":"산은·기은이 실사 후 이르면 내년 1월 말 합병 계획을 공식화할 계획이고 금융위에도 보고한 것으로 전해집니다(회계실사 자문 딜로이트안진). 비은행 확대엔 긍정적이나 KDB생명 K-ICS가 71.8%(권고 130%)로 자본확충 부담(약 8,750억 추정)과 기은 CET1 11.53%가 변수입니다. 12/7 '검토 중(미확정)' 공시가 합병 방식으로 구체화된 단계입니다."}],
 "005440":[{"date":"2026-12-09","time":"09:00","cat":"정책·수급","impact":"호재",
   "title":"유안타 “주가누르기 방지법이 시작점…지주사 주주환원 확대 불가피” — 지주사 강세 지속",
   "summary":"PBR 0.8배 미만 지주사에 상속·증여세 비상장 평가방식을 적용하는 법(2028년 시행)과 자본시장대전환위 출범으로 배당·자사주 소각 압력이 커진다는 분석입니다. 10:20 현대지에프홀딩스 +2.68%로 테마가 이어졌다가 오후 들어 차익 매물로 반락했습니다."}],
}
B=[]
for p in D['tracks']['B']['picks']:
    p=dict(p)
    if p['code'] in newissuesB:
        p['issues']=(p.get('issues') or [])+newissuesB[p['code']]
    B.append(p)
payload['tracks']={"B":{"picks":B}}

json.dump(payload,open('payload.json','w',encoding='utf-8'),ensure_ascii=False,indent=1)
print('asOf',asof_s)
for r in rows: print(r['track'],r['name'],r['price'],r['ret'],r['baseRet'],r['state'])
print('B issues:',[(p['name'],len(p.get('issues') or [])) for p in B])
