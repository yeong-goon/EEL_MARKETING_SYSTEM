"""
modules/analytics.py
데이터 로그를 읽고 대시보드용 통계 데이터를 생성하는 모듈
"""
import os
import csv
import datetime
from dotenv import load_dotenv
from facebook_business.api import FacebookAdsApi
from facebook_business.adobjects.adaccount import AdAccount
from facebook_business.exceptions import FacebookRequestError

load_dotenv()
LOG_FILE = './data/upload_log.csv'
LEGACY_FILE = './data/legacy_mapping.csv'

def init_fb_api():
    """Facebook API 초기화"""
    try:
        my_access_token = os.getenv('FB_ACCESS_TOKEN')
        my_ad_account_id = os.getenv('FB_AD_ACCOUNT_ID')
        if my_access_token and my_ad_account_id:
            FacebookAdsApi.init(access_token=my_access_token)
            return f"act_{my_ad_account_id}"
    except Exception as e:
        print(f"⚠️ Facebook API 초기화 실패: {e}")
    return None

def get_date_preset(period):
    """프론트엔드 기간 설정을 FB API date_preset으로 변환"""
    mapping = {
        'today': 'today',
        'yesterday': 'yesterday',
        'last_7': 'last_7d',
        'last_14': 'last_14d',
        'last_30': 'last_30d',
        'this_week': 'this_week_mon_today',
        'last_week': 'last_week_mon_sun',
        'this_month': 'this_month',
        'last_month': 'last_month',
        'max': 'maximum'
    }
    return mapping.get(period, 'last_30d')

def get_dashboard_data(period='last_7', start_date=None, end_date=None):
    """
    upload_log.csv를 읽어 상품 목록을 구성하고,
    Facebook API를 통해 실제 성과 데이터(ROAS, CTR 등)를 매핑하여 반환합니다.
    """
    products = {}
    ad_id_map = {} # Ad ID -> Product Name 매핑
    
    # 1. 로그 파일에서 실제 업로드된 상품 목록 읽기
    if os.path.exists(LOG_FILE):
        with open(LOG_FILE, 'r', encoding='utf-8-sig') as f:
            reader = csv.DictReader(f)
            for row in reader:
                p_name = row.get('product_name', 'Unknown')
                ad_id = row.get('ad_id')
                
                if p_name not in products:
                    products[p_name] = {
                        'name': p_name,
                        'stats': {
                            'spend': 0, 'impressions': 0, 'clicks': 0,
                            'purchases': 0, 'purchase_value': 0, 'add_to_cart': 0
                        }
                    }
                
                if ad_id:
                    ad_id_map[ad_id] = p_name
    
    # 1-2. 레거시 매핑 파일 읽기 (과거 데이터 추가)
    if os.path.exists(LEGACY_FILE):
        with open(LEGACY_FILE, 'r', encoding='utf-8-sig') as f:
            reader = csv.DictReader(f)
            for row in reader:
                p_name = row.get('product_name', 'Unknown')
                ad_id = row.get('ad_id')
                
                if p_name not in products:
                    products[p_name] = {
                        'name': p_name,
                        'stats': {
                            'spend': 0, 'impressions': 0, 'clicks': 0,
                            'purchases': 0, 'purchase_value': 0, 'add_to_cart': 0
                        }
                    }
                
                if ad_id:
                    ad_id_map[ad_id] = p_name

    # 2. Facebook API 데이터 조회 (로그가 있는 경우)
    api_success = False
    error_msg = None
    product_trends = {} # 상품별 주별 트렌드 데이터 저장소
    
    
    if products:
        account_id = init_fb_api()
        if account_id:
            try:
                account = AdAccount(account_id)

                # --- 1. 메인 통계 데이터 조회 (선택된 기간) ---
                params = {
                    'level': 'ad',
                    'limit': 5000
                }
                
                if period == 'custom' and start_date and end_date:
                    params['time_range'] = {'since': start_date, 'until': end_date}
                    print(f"📅 [Analytics] Custom Time Range Applied: {start_date} ~ {end_date}")
                else:
                    params['date_preset'] = get_date_preset(period)
                    if period == 'custom':
                        print("⚠️ [Analytics] Custom period requested but missing dates. Fallback to last_30d.")

                fields = ['ad_id', 'spend', 'impressions', 'inline_link_clicks', 'actions', 'action_values']
                
                insights = account.get_insights(fields=fields, params=params)
                
                for item in insights:
                    ad_id = item.get('ad_id')
                    if ad_id in ad_id_map:
                        p_name = ad_id_map[ad_id]
                        stats = products[p_name]['stats']
                        
                        # 기본 지표 합산 (None일 경우 0 처리)
                        stats['spend'] += float(item.get('spend') or 0)
                        stats['impressions'] += int(item.get('impressions') or 0)
                        stats['clicks'] += int(item.get('inline_link_clicks') or 0)
                        
                        # Actions (구매, 장바구니) - 다양한 키워드 대응
                        # omni_purchase(전체), purchase(웹), offsite_conversion(픽셀) 중 있는 값을 사용
                        actions_map = {a['action_type']: float(a['value']) for a in item.get('actions', [])}
                        
                        # 1. 구매 수 (Purchases)
                        if 'offsite_conversion.fb_pixel_purchase' in actions_map:
                            stats['purchases'] += actions_map['offsite_conversion.fb_pixel_purchase']
                        elif 'purchase' in actions_map:
                            stats['purchases'] += actions_map['purchase']
                        elif 'omni_purchase' in actions_map:
                            stats['purchases'] += actions_map['omni_purchase']

                        # 2. 장바구니 (Add to Cart)
                        if 'offsite_conversion.fb_pixel_add_to_cart' in actions_map:
                            stats['add_to_cart'] += actions_map['offsite_conversion.fb_pixel_add_to_cart']
                        elif 'add_to_cart' in actions_map:
                            stats['add_to_cart'] += actions_map['add_to_cart']
                        elif 'omni_add_to_cart' in actions_map:
                            stats['add_to_cart'] += actions_map['omni_add_to_cart']
                                
                        # 3. 구매 가치 (Purchase Value for ROAS)
                        vals_map = {a['action_type']: float(a['value']) for a in item.get('action_values', [])}
                        
                        if 'offsite_conversion.fb_pixel_purchase' in vals_map:
                            stats['purchase_value'] += vals_map['offsite_conversion.fb_pixel_purchase']
                        elif 'purchase' in vals_map:
                            stats['purchase_value'] += vals_map['purchase']
                        elif 'omni_purchase' in vals_map:
                            stats['purchase_value'] += vals_map['omni_purchase']
                        
                # --- 2. 주별 트렌드 데이터 조회 (API last_28d, 7일 단위) ---
                try:
                    trend_params = {
                        'level': 'ad',
                        'limit': 5000,
                        'date_preset': 'last_28d',
                        'time_increment': 7
                    }
                    # reach(도달) 추가하여 빈도 계산에 사용
                    trend_fields = ['ad_id', 'spend', 'impressions', 'inline_link_clicks', 'action_values', 'reach', 'date_start', 'date_stop']
                    trend_insights = account.get_insights(fields=trend_fields, params=trend_params)

                    for item in trend_insights:
                        ad_id = item.get('ad_id')
                        if ad_id in ad_id_map:
                            p_name = ad_id_map[ad_id]
                            d_start = item.get('date_start')
                            d_stop = item.get('date_stop')
                            key = f"{d_start}|{d_stop}" # 기간을 키로 사용

                            if p_name not in product_trends:
                                product_trends[p_name] = {}
                            
                            if key not in product_trends[p_name]:
                                product_trends[p_name][key] = {'spend': 0.0, 'imp': 0, 'clicks': 0, 'val': 0.0, 'reach': 0, 'start': d_start, 'stop': d_stop}
                            
                            bucket = product_trends[p_name][key]
                            bucket['spend'] += float(item.get('spend') or 0)
                            bucket['imp'] += int(item.get('impressions') or 0)
                            bucket['clicks'] += int(item.get('inline_link_clicks') or 0)
                            bucket['reach'] += int(item.get('reach') or 0)
                            
                            # Value (ROAS 계산용) - 중복 합산 방지
                            vals_map = {a['action_type']: float(a['value']) for a in item.get('action_values', [])}
                            if 'offsite_conversion.fb_pixel_purchase' in vals_map:
                                bucket['val'] += vals_map['offsite_conversion.fb_pixel_purchase']
                            elif 'purchase' in vals_map:
                                bucket['val'] += vals_map['purchase']
                            elif 'omni_purchase' in vals_map:
                                bucket['val'] += vals_map['omni_purchase']
                except Exception as e:
                    print(f"⚠️ Trend data fetch failed: {e}")
                    # 트렌드 데이터 조회 실패 시 메인 로직은 계속 진행

                api_success = True
            except FacebookRequestError as e:
                error_msg = f"Facebook API 오류: {e.api_error_message()} (Code: {e.api_error_code()})"
                print(f"❌ {error_msg}")
            except Exception as e:
                error_msg = f"데이터 조회 중 예외 발생 (연결/타임아웃 등): {str(e)}"
                print(f"❌ {error_msg}")
                # API 오류 시 0으로 유지됨
        else:
            error_msg = "Facebook API 초기화 실패 (.env 설정을 확인하세요)"

    # 4. 최종 데이터 가공
    result_list = []
    
    # 전체 평균 계산을 위한 누적 변수
    total_agg = {
        'spend': 0, 'impressions': 0, 'clicks': 0, 
        'purchase_value': 0, 'purchases': 0, 'add_to_cart': 0,
        'count': 0
    }

    for idx, (p_name, info) in enumerate(products.items()):
        stats = info['stats']
        spend = stats['spend']
        impressions = stats['impressions']
        clicks = stats['clicks']
        purchases = stats['purchases']
        purchase_value = stats['purchase_value']
        add_to_cart = stats['add_to_cart']
        
        # 지표 계산 (Division by Zero 방지)
        ctr = round((clicks / impressions * 100), 2) if impressions > 0 else 0
        roas = int(purchase_value / spend * 100) if spend > 0 else 0
        cpa = int(spend / purchases) if purchases > 0 else 0
        cvr = round((purchases / clicks * 100), 2) if clicks > 0 else 0
        click_to_cart = (add_to_cart / clicks * 100) if clicks > 0 else 0
        cart_to_purch = (purchases / add_to_cart * 100) if add_to_cart > 0 else 0

        # 상태 결정 로직
        status = 'Normal'
        status_priority = 3
        if roas > 350:
            status = 'Cash Cow'
            status_priority = 5
        elif ctr > 3.5 and roas < 200:
            status = 'Hook'
            status_priority = 2
        elif roas < 120:
            status = 'Warning'
            status_priority = 1
        elif ctr > 3.0:
            status = 'Potential'
            status_priority = 4
            
        # [실제 데이터] 주별 트렌드 및 피로도 데이터 구성
        trend_roas = []
        trend_ctr = []
        trend_spend = []
        trend_freq = []
        trend_labels = []
        trend_details = [] # 툴팁용 상세 데이터

        if p_name in product_trends:
            # 날짜순 정렬 (과거 -> 최신)
            # 키 포맷이 "YYYY-MM-DD|..." 이므로 문자열 정렬하면 날짜순이 됨
            sorted_keys = sorted(product_trends[p_name].keys())
            
            for key in sorted_keys:
                b = product_trends[p_name][key]
                
                # 라벨 생성 (MM/DD ~ MM/DD)
                try:
                    s_dt = datetime.datetime.strptime(b['start'], '%Y-%m-%d')
                    e_dt = datetime.datetime.strptime(b['stop'], '%Y-%m-%d')
                    lbl = f"{s_dt.strftime('%m/%d')}~{e_dt.strftime('%m/%d')}"
                except:
                    lbl = f"{b['start']}~{b['stop']}"
                
                trend_labels.append(lbl)
                trend_roas.append(int(b['val'] / b['spend'] * 100) if b['spend'] > 0 else 0)
                trend_ctr.append(round(b['clicks'] / b['imp'] * 100, 2) if b['imp'] > 0 else 0)
                trend_spend.append(int(b['spend']))
                trend_freq.append(round(b['imp'] / b['reach'], 2) if b['reach'] > 0 else 0)
                
                # 상세 데이터 저장
                trend_details.append({
                    'spend': int(b['spend']),
                    'val': int(b['val']),
                    'clicks': b['clicks'],
                    'imp': b['imp']
                })

        product_data = {
            'id': idx + 1,
            'name': p_name,
            'spend': spend,
            'roas': roas,
            'ctr': ctr,
            'cpa': cpa,
            'cvr': cvr,
            'status': status,
            'statusPriority': status_priority,
            'funnelRates': {
                'ctr': ctr,
                'clickToCart': click_to_cart,
                'cartToPurch': cart_to_purch
            },
            'funnelAbs': {
                'impression': int(impressions)
            },
            # 주별 트렌드 (ROAS & CTR)
            'weekly_trend': {
                'labels': trend_labels,
                'roas': trend_roas,
                'ctr': trend_ctr,
                'spend': trend_spend,
                'details': trend_details
            },
            # 피로도 데이터 (빈도 & CTR)
            'fatigue': {
                'labels': trend_labels,
                'freq': trend_freq,
                'ctrTrend': trend_ctr
            }
        }
        result_list.append(product_data)

        # 전체 누적
        total_agg['spend'] += spend
        total_agg['impressions'] += impressions
        total_agg['clicks'] += clicks
        total_agg['purchase_value'] += purchase_value
        total_agg['purchases'] += purchases
        total_agg['add_to_cart'] += add_to_cart
        total_agg['count'] += 1

    # 5. 전체 평균 계산 (가중 평균)
    g_spend = total_agg['spend']
    g_imp = total_agg['impressions']
    g_clicks = total_agg['clicks']
    g_val = total_agg['purchase_value']
    count = total_agg['count'] if total_agg['count'] > 0 else 1

    global_avg = {
        'ctr': round((g_clicks / g_imp * 100), 2) if g_imp > 0 else 0,
        'roas': int((g_val / g_spend * 100)) if g_spend > 0 else 0,
        'spend': int(g_spend),
        'cvr': round((total_agg['purchases'] / g_clicks * 100), 2) if g_clicks > 0 else 0,
        'clickToCart': round((total_agg['add_to_cart'] / g_clicks * 100), 1) if g_clicks > 0 else 0,
        'impression': int(g_imp / count)
    }

    # Top 5 평균 계산
    sorted_by_roas = sorted(result_list, key=lambda x: x['roas'], reverse=True)[:5]
    top5_avg = {
        'ctr': 0, 'cvr': 0, 'clickToCart': 0, 'impression': 0
    }
    if sorted_by_roas:
        for p in sorted_by_roas:
            top5_avg['ctr'] += p['funnelRates']['ctr']
            top5_avg['cvr'] += p['cvr']
            top5_avg['clickToCart'] += p['funnelRates']['clickToCart']
            top5_avg['impression'] += p['funnelAbs']['impression']
        
        top5_count = len(sorted_by_roas)
        top5_avg = {k: round(v / top5_count, 2) for k, v in top5_avg.items()}
        top5_avg['impression'] = int(top5_avg['impression'])

    return {
        'products': result_list,
        'globalAvg': global_avg,
        'top5Avg': top5_avg,
        'error': error_msg
    }