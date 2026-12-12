"""오사카 상담 심화용 구매 데이터. 과거 개인 구매 기록·DB 쓰기·모델 호출 없음.
python osaka_purchase_data.py / --live-fx / --need 18 / --remaining-budget 3000
"""
import argparse
from copy import deepcopy
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_CEILING
import json
import os
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent


def get_products(group='cooling_sheet'):
    rows = json.loads((ROOT/'osaka_care_products.json').read_text(encoding='utf-8'))
    if group not in {'all'} | {r['comparison_group'] for r in rows}:
        raise ValueError('지원하는 비교군: cooling_sheet / medicated_patch / all')
    return [r for r in rows if group == 'all' or r['comparison_group'] == group]


def get_fx(mode='demo'):
    """demo는 재현용 가상 환율. live는 조회 실패를 명시하며 demo로 대체하지 않음."""
    if mode == 'demo':
        return dict(ok=True, rate=9.5, base='JPY', quote='KRW', rate_date=None,
                    source='demo_fixture', note='1엔=9.5원은 시연용 가상 값. 실제 환율 아님')
    if mode != 'live':
        raise ValueError('환율 모드는 demo 또는 live입니다.')
    url='https://api.frankfurter.dev/v2/rate/jpy/krw'
    try:
        with urlopen(Request(url, headers={'Accept':'application/json','User-Agent':'OsakaPurchaseDemo/2'}),timeout=10) as r:
            data=json.load(r)
        rate=Decimal(str(data['rate']))
        if not rate.is_finite() or rate <= 0 or data['base'].upper() != 'JPY' or data['quote'].upper() != 'KRW':
            raise ValueError('환율 응답 형식 오류')
        return dict(ok=True, rate=float(rate), base='JPY', quote='KRW',
                    rate_date=date.fromisoformat(data['date']).isoformat(), source=url,
                    fetched_at=datetime.now(timezone.utc).isoformat(),note='최신 제공 기준환율. 카드 청구 환율과 다를 수 있음')
    except (OSError, ValueError, KeyError, TypeError) as e:
        return dict(ok=False,rate=None,source=url,error=type(e).__name__,note='환율 미확인: 원화 예산 비교·추천 보류')


def _int(value, name):
    if isinstance(value,bool) or not isinstance(value,int) or value < 0:
        raise ValueError(f'{name}은 0 이상의 정수여야 합니다.')
    return value


def build_comparison(needed_units=4, remaining_budget_krw=678400, fx=None, owned_units=0, group='cooling_sheet'):
    """구매 데이터 표. 필요한 매수는 사용자/시연 입력이며 사용법·투약량 처방이 아니다.
    owned_units는 현재 대화에서 확인한 동일 종류의 보유량. 개인 과거 구매 기록을 읽지 않는다.
    """
    need=_int(needed_units,'필요량'); owned=_int(owned_units,'보유량')
    budget=_int(remaining_budget_krw,'잔여 예산'); fx=get_fx() if fx is None else deepcopy(fx)
    if group != 'cooling_sheet' and group != 'medicated_patch':
        raise ValueError('서로 다른 용도는 단가 순위에 섞지 않습니다. 비교군을 선택하세요.')
    if group == 'medicated_patch':
        return dict(status='purpose_check',products=get_products(group),recommended=None,
                    note='샤론파스는 의약품입니다. 포장 가격 자료만 제공하며 도보량으로 사용 매수나 구매를 자동 결정하지 않습니다. 약사에게 사용 가능 여부·제품 설명을 확인하세요.')
    shortage=max(need-owned,0)
    rows=get_products(group)
    rate=Decimal(str(fx['rate'])) if fx.get('ok') else None
    if rate is not None and (not rate.is_finite() or rate <= 0):
        raise ValueError('환율은 유효한 양수여야 합니다.')
    for p in rows:
        packs=int((Decimal(shortage)/p['unit_count']).to_integral_value(rounding=ROUND_CEILING))
        total=packs*p['price']; converted=Decimal(total)*rate if rate is not None else None
        p.update(quantity=packs,total_units=packs*p['unit_count'],
                 leftover_units=max(packs*p['unit_count']-shortage,0),
                 unit_price_jpy=round(p['price']/p['unit_count'],2),total_jpy=total,
                 total_krw=None if converted is None else float(round(converted,2)),
                 within_budget=None if converted is None else converted <= budget,
                 over_twice_needed=bool(shortage and packs*p['unit_count']>shortage*2))
    affordable=[p for p in rows if p['within_budget'] is True]
    cheapest=min(affordable,key=lambda p:(p['total_jpy'],p['leftover_units'])) if affordable else None
    minunit=min(p['unit_price_jpy'] for p in rows)
    status='no_purchase_needed' if shortage==0 else ('compare_only' if not fx.get('ok') else ('ready' if cheapest else 'budget_hold'))
    return dict(status=status,needed_units=need,owned_units=owned,shortage=shortage,remaining_budget_krw=budget,
                fx=fx,products=rows,lowest_total_id=None if status!='ready' else cheapest['id'],
                lowest_unit_ids=[p['id'] for p in rows if p['unit_price_jpy']==minunit],
                notes=['가격 기준 후보이며 최종 구매 결정은 구매 에이전트가 합니다.',
                       '온라인 관측 가격. 현장 가격·재고·배송 가능 시점은 미확인입니다.',
                       '배송비·카드 수수료·포인트는 미반영. 동일 SKU의 동일한 현장 조건으로 확인 후 구매하세요.',
                       '필요량은 시연 가정 또는 사용자 입력. 효과 우열·의약품 사용량을 추정하지 않습니다.'])


def attach_osaka_purchase_data(context, fx_mode='demo'):
    """구매 상품·환율만 보완한다. 전달받은 일정·예산·통화·spending은 유지한다.
    """
    ctx=deepcopy(context)
    from purchase_destination_data import attach_destination_catalog, destination
    city, _ = destination(ctx)
    if city != 'japan':
        result=attach_destination_catalog(ctx)
        result['purchase_data_detail'].setdefault('fx',{'ok':True,'rate':None,'source':'purchase_node_pending'})
        return result
    # Keep the lead's budget, currency, spending, and schedule unchanged.
    spent=(ctx.get('spending') or {}).get('trip_spent')
    ctx['products']=get_products('all')
    fx=get_fx(fx_mode) if (ctx.get('trip') or {}).get('currency')=='KRW' else {'ok':True,'rate':None,'base':'JPY','quote':(ctx.get('trip') or {}).get('currency'),'source':'purchase_node'}
    ctx['purchase_data_detail']=dict(fx=fx,other_purpose_products=get_products('medicated_patch'),
         personal_history_used=False,ledger_total=spent,
         notes=['여행 예산·통화·사용액·지출 내역은 입력 context 값을 그대로 유지.',
                '전체 후보를 전달하고 사용자의 직접 입력에서 용도·브랜드 조건을 읽는다.'])
    ctx['purchase_data_detail']['catalog_products'] = get_products('all')
    return ctx


def configure_legacy_advisor_fx(context):
    """기존 advisor의 FX_JPY_KRW 환경변수 연결. 새 비교 엔진은 get_fx 결과를 직접 사용한다.
    live 실패 시 기존 9.5 기본값 사용을 막기 위해 중단한다. 호출자가 실패를 표시해야 한다.
    """
    fx=(context.get('purchase_data_detail') or {}).get('fx')
    if not fx or fx.get('base')!='JPY' or fx.get('quote')!='KRW':return
    if not fx.get('ok'):
        raise RuntimeError('환율 조회 실패로 원화 예산 비교를 보류합니다. 잠시 후 다시 시도하세요.')
    os.environ['FX_JPY_KRW']=str(fx['rate'])


def main():
    parser=argparse.ArgumentParser(description='오사카 구매 상담 심화 데이터 시연')
    parser.add_argument('--context-demo', action='store_true', help='일정·컨디션·상품 속성 대조 시연')
    parser.add_argument('--need',type=int,default=4)
    parser.add_argument('--owned',type=int,default=0)
    parser.add_argument('--remaining-budget',type=int,default=678400)
    parser.add_argument('--live-fx',action='store_true')
    parser.add_argument('--group',choices=['cooling_sheet','medicated_patch'],default='cooling_sheet')
    args=parser.parse_args()
    if args.context_demo:
        from osaka_context_demo import run_demo
        run_demo()
        return
    result=build_comparison(args.need,args.remaining_budget,get_fx('live' if args.live_fx else 'demo'),args.owned,args.group)
    out=ROOT/'output';out.mkdir(exist_ok=True)
    (out/'osaka_comparison.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print('상태:',result['status'])
    if result.get('products') and args.group=='cooling_sheet':
        for p in result['products']:
            print(f"{p['id']}: {p['name']} / {p['quantity']}포장 / 총 {p['total_jpy']}엔 / {p['total_krw']}원 / 남음 {p['leftover_units']}매")
        print('필요량 구매 최저 총액 후보:',result['lowest_total_id'])
        print('매당 최저가 후보:',', '.join(result['lowest_unit_ids']))
        print('환율:',result['fx'])
    else:
        print(result['note'])
    print('결과:',out/'osaka_comparison.json')
    if result.get('status')=='compare_only':
        raise SystemExit(1)


if __name__=='__main__':
    main()
