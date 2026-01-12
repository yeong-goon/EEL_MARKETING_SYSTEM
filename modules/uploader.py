import os
import unicodedata
import csv
import time
import shutil
import datetime
import urllib.parse
from dotenv import load_dotenv
from facebook_business.api import FacebookAdsApi
from facebook_business.exceptions import FacebookRequestError
from facebook_business.adobjects.adaccount import AdAccount
from facebook_business.adobjects.campaign import Campaign

# --- 설정 ---
load_dotenv()

# Facebook API 정보
my_access_token = os.getenv('FB_ACCESS_TOKEN')
my_ad_account_id = f"act_{os.getenv('FB_AD_ACCOUNT_ID')}"
my_page_id = os.getenv('FB_PAGE_ID')
my_instagram_id = os.getenv('FB_INSTAGRAM_ID')

# 캠페인 설정
CAMPAIGN_NAME = '[TEST] 2512_신규기획_반응검증_v5_Sales' # 사용할 캠페인 이름

# 폴더 및 파일 경로
IMAGE_FOLDER = './images'
PROCESSED_FOLDER = './processed_images'
LOG_FILE = './data/upload_log.csv'
LINKS_FILE = './data/product_links.csv'

# 스크립트 실행마다 고유 ID 생성 (로그 및 롤백용)
run_id = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")

# --- 함수 정의 ---

def log_success(current_run_id, ad_id, product_name, ad_name):
    """광고 생성 성공 시 로그 파일에 즉시 기록합니다."""
    write_header = not os.path.exists(LOG_FILE) or os.path.getsize(LOG_FILE) == 0 # 파일이 없거나 비어있으면 헤더 작성
    with open(LOG_FILE, 'a', newline='', encoding='utf-8-sig') as f:
        writer = csv.DictWriter(f, fieldnames=['run_id', 'ad_id', 'product_name', 'ad_name'])
        if write_header:
            writer.writeheader()
        writer.writerow({'run_id': current_run_id, 'ad_id': ad_id, 'product_name': product_name, 'ad_name': ad_name})

# --- 스크립트 시작 ---

# 1. Facebook API 연결 및 픽셀 확인
try:
    FacebookAdsApi.init(access_token=my_access_token)
    account = AdAccount(my_ad_account_id)

    # 판매 캠페인은 픽셀이 필수적이므로, 계정에 연결된 첫 번째 픽셀을 가져옵니다.
    pixels = account.get_ads_pixels(fields=['name', 'id'])
    if not pixels:
        print("❌ 에러: 광고 계정에 연결된 픽셀이 없습니다. (판매 캠페인은 픽셀이 필수입니다)")
        exit()
    my_pixel_id = pixels[0]['id']
    print(f"✅ 픽셀 선택 완료: {pixels[0].get('name', 'Unknown')} (ID: {my_pixel_id})")

    print("🚀 광고 자동 생성 시스템 가동 시작...")
except Exception as e:
    print(f"❌ API 연결 실패: {e}")
    exit()

# 2. 캠페인 준비
print(f"\n--- [1단계] 캠페인 '{CAMPAIGN_NAME}' 준비 중 ---")
try:
    # 설정된 이름과 동일한 활성/일시중단 상태의 캠페인이 있는지 확인합니다.
    campaigns = account.get_campaigns(fields=['name', 'id'], params={'effective_status': ['ACTIVE', 'PAUSED']})
    target_campaign = next((c for c in campaigns if c.get('name') == CAMPAIGN_NAME), None)

    if target_campaign:
        campaign_id = target_campaign['id']
        print(f"✅ 기존 캠페인을 사용합니다: {target_campaign['name']}")
    else:
        # 캠페인이 없으면 새로 생성합니다.
        campaign = account.create_campaign(params={
            'name': CAMPAIGN_NAME,
            'objective': 'OUTCOME_SALES',
            'status': 'PAUSED',
            'special_ad_categories': [],
            'is_adset_budget_sharing_enabled': False,
        })
        campaign_id = campaign['id']
        print(f"새 캠페인을 만들었습니다: {campaign['name']}")
except Exception as e:
    print(f"❌ 캠페인 설정 중 에러: {e}")
    exit()

# 3. 이미지 파일 및 작업 목록 준비
if not os.path.exists(IMAGE_FOLDER):
    print(f"❌ 에러: 이미지 폴더 '{IMAGE_FOLDER}'가 존재하지 않습니다.")
    exit()

# [수정] 파일명 기반 그룹화 로직 적용
all_files = [f for f in os.listdir(IMAGE_FOLDER) if os.path.isfile(os.path.join(IMAGE_FOLDER, f)) and f.lower().endswith(('.png', '.jpg', '.jpeg'))]

tasks = []
carousel_groups = {}

for filename in all_files:
    filename_nfc = unicodedata.normalize('NFC', filename)
    
    # 1. 단일 이미지 (tmp로 시작)
    if filename_nfc.startswith('tmp'):
        tasks.append({'type': 'single', 'key': filename, 'files': [filename]})
        
    # 2. 캐러셀 이미지 (car로 시작)
    elif filename_nfc.startswith('car'):
        # 형식: car{번호}_{제품명}_{색상}_{이미지번호}_{비율}_{순서}
        try:
            name_body = filename_nfc.rsplit('.', 1)[0]
            parts = name_body.split('_')
            # 6개 파트여야 함 (순서 포함)
            if len(parts) == 6:
                # 그룹 키: 순서를 제외한 앞부분 (예: car1_제품_색상_1_45)
                group_key = "_".join(parts[:-1])
                if group_key not in carousel_groups:
                    carousel_groups[group_key] = []
                carousel_groups[group_key].append(filename)
        except Exception:
            pass

# 캐러셀 그룹을 작업 목록에 추가 (순서대로 정렬)
for key, files in carousel_groups.items():
    # 파일명 끝의 {순서} 기준으로 정렬
    sorted_files = sorted(files, key=lambda x: int(unicodedata.normalize('NFC', x).rsplit('.', 1)[0].split('_')[-1]))
    tasks.append({'type': 'carousel', 'key': key, 'files': sorted_files})

total_tasks = len(tasks)

# 로그 파일을 확인하여 이미 처리된 작업은 건너뜁니다
completed_ad_names = set()
if os.path.exists(LOG_FILE):
    with open(LOG_FILE, 'r', encoding='utf-8-sig') as f:
        try:
            reader = csv.DictReader(f)
            for row in reader:
                if 'ad_name' in row:
                    completed_ad_names.add(row['ad_name'])
        except Exception as e:
            print(f"⚠️ '{LOG_FILE}' 파일을 읽는 중 오류 발생 (이어하기 기능에 영향이 있을 수 있음): {e}")

tasks_to_process = []
for t in tasks:
    # 작업의 ad_name(확장자 없는 이름)을 미리 계산하여 로그와 비교
    t_key = unicodedata.normalize('NFC', t['key'])
    if t['type'] == 'carousel':
        t_ad_name = t_key
    else:
        t_ad_name = t_key.rsplit('.', 1)[0]
    
    if t_ad_name not in completed_ad_names:
        tasks_to_process.append(t)

skipped_count = total_tasks - len(tasks_to_process)

print(f"\n--- [2단계] 광고 소재 {total_tasks}개 발견 (완료: {skipped_count}개 / 남은 작업: {len(tasks_to_process)}개) ---")

confirm = input(f"👉 남은 {len(tasks_to_process)}개의 광고를 생성합니다. 진행하시겠습니까? (Enter: 시작 / n: 종료): ")
if confirm.lower() == 'n':
    print("🚫 작업이 취소되었습니다.")
    exit()

# 4. 기존 광고 세트 및 제품 링크 불러오기

# 중복 생성을 방지하기 위해 캠페인 내 기존 광고 세트를 미리 불러옵니다.
print("\n🔍 기존 광고 세트 정보를 불러오는 중...")
created_adsets = {}
try:
    campaign_obj = Campaign(campaign_id)
    existing_adsets = campaign_obj.get_ad_sets(
        fields=['name', 'id'],
        params={'effective_status': ['ACTIVE', 'PAUSED']}
    )
    for adset in existing_adsets:
        if adset.get('name'):
            created_adsets[adset['name']] = adset['id']
    
    if created_adsets:
        print(f"   ✅ {len(created_adsets)}개의 기존 광고 세트를 불러왔습니다.")
    else:
        print("   ℹ️ 기존에 생성된 광고 세트가 없습니다. 새로 생성합니다.")

except FacebookRequestError as e:
    print(f"   ❌ 기존 광고 세트 정보를 불러오는 중 API 오류 발생: {e}")
    exit()
except Exception as e:
    print(f"   ❌ 기존 광고 세트 정보를 불러오는 중 예상치 못한 오류 발생: {e}")
    exit()

# 제품별 링크 정보를 CSV 파일에서 불러옵니다.
product_links = {}
if os.path.exists(LINKS_FILE):
    with open(LINKS_FILE, 'r', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f) # DictReader 사용
        try:
            for row in reader:
                p_name = row.get('product_name', '').strip()
                link = row.get('link', '').strip()
                if p_name and link:
                    product_links[p_name] = link
            if product_links:
                print(f"✅ '{LINKS_FILE}'에서 {len(product_links)}개의 제품 링크를 불러왔습니다.")
        except StopIteration:
            pass # 파일이 비어있는 경우
else:
    # 파일이 없으면 헤더를 포함한 새 파일을 생성합니다.
    with open(LINKS_FILE, 'w', newline='', encoding='utf-8-sig') as f:
        writer = csv.writer(f)
        writer.writerow(['product_name', 'link'])

# --- 5. 광고 생성 루프 ---
print("\n🚀 업로드 시작! (작업을 중단하려면 Ctrl+C를 누르세요)")
resources_for_current_file = []
try:
    for i, task in enumerate(tasks_to_process, 1):
        resources_for_current_file.clear() # 각 파일 처리 시작 시 롤백 리스트 초기화
        try:
            is_carousel = (task['type'] == 'carousel')
            task_key = task['key']     # 로그 및 식별용 키 (단일: 파일명, 캐러셀: 그룹키)
            task_files = task['files'] # 실제 처리할 파일 목록

            # 파싱을 위한 이름 본문 추출
            if is_carousel:
                name_body = task_key # 그룹키 자체가 이름 본문 (확장자 없음)
            else:
                name_body = unicodedata.normalize('NFC', task_key).rsplit('.', 1)[0]
            
            parts = name_body.split('_')
            
            template_name = parts[0]
            product_name = "Unknown"
            ad_name = name_body

            # 파일명 규칙: {템플릿}_{제품명}_{색상}_{이미지번호}_{비율코드}
            # 캐러셀의 경우 그룹키가 이미 5부분으로 구성됨 (순서 제외됨)
            if len(parts) == 5:
                template_number = template_name[3:] # 예: '1'
                product_name = parts[1] # 예: 비기너세트
                color = parts[2]        # 예: lp
                image_number = parts[3] # 예: 1
                ratio_code = parts[4]   # 예: 45
                
                # [수정] ad_name을 실제 광고 이름(Full Name)과 동일하게 설정
                ad_name = f"{template_name}_{product_name}_{color}_{image_number}_{ratio_code}"
            else:
                raise Exception(f"네이밍 규칙 위반: 식별자가 5개의 부분으로 구성되어야 합니다. (Key: {task_key})")

            # 기본 타겟팅 설정
            base_targeting = {
                "age_range": [18, 40],
                "flexible_spec": [{"interests": [{"id": "6003247127613", "name": "발레(댄스)"}]}],
                "genders": [2],
                "geo_locations": {"countries": ["KR"], "location_types": ["home", "recent"]},
                "targeting_automation": {"advantage_audience": 1},
                "publisher_platforms": ["instagram"],
                "facebook_positions": [],
                "device_platforms": ["mobile", "desktop"]
            }

            # 비율 코드에 따라 노출 위치 및 세트 이름 분기
            if ratio_code == '45':
                ratio_label = 'Feed'
                base_targeting["instagram_positions"] = ["stream", "profile_feed", "explore", "explore_home"]
            elif ratio_code == '916':
                ratio_label = 'Story_Reels'
                base_targeting["instagram_positions"] = ["story", "reels", "profile_reels"]
            else:
                raise Exception(f"네이밍 규칙 위반: 비율 코드는 '45' 또는 '916'이어야 합니다. (파일명: {filename})")

            adset_name = f'[세트] {product_name} ({ratio_label})'
            
            print(f"\n>> [{i}/{len(tasks_to_process)}] 처리 중: {product_name} / {ad_name} ({ratio_label})")

            # 5-1. 광고 세트 준비 (없으면 생성, 있으면 재사용)
            if adset_name not in created_adsets:
                adset = account.create_ad_set(params={
                    'name': adset_name,
                    'campaign_id': campaign_id,
                    'billing_event': 'IMPRESSIONS',
                    'optimization_goal': 'OFFSITE_CONVERSIONS', # 전환수 극대화
                    'daily_budget': '10000',
                    'bid_strategy': 'LOWEST_COST_WITHOUT_CAP',
                    'destination_type': 'WEBSITE',
                    'promoted_object': {
                        'pixel_id': my_pixel_id,
                        'custom_event_type': 'PURCHASE' # 구매 전환
                    },
                    'targeting': base_targeting,
                    'status': 'PAUSED',
                })
                created_adsets[adset_name] = adset['id']
                resources_for_current_file.append(adset)
                print(f"   ㄴ 새 광고 세트 생성: {adset_name}")
            else:
                print(f"   ♻️ 기존 광고 세트 사용: {adset_name}")
            
            adset_id = created_adsets[adset_name]

            # 5-2. 이미지 업로드 (캐러셀 vs 단일)
            child_attachments = []
            image_hash = None

            if is_carousel:
                print(f"   📸 캐러셀 이미지 일괄 업로드 중...")
                
                for sub_file in task_files:
                    sub_img_path = os.path.join(IMAGE_FOLDER, sub_file)
                    sub_image = account.create_ad_image(params={'filename': sub_img_path})
                    
                    # 카드별 정보 구성
                    card_name = sub_file.rsplit('.', 1)[0] # 파일명을 카드 제목으로 사용
                    child_attachments.append({
                        'image_hash': sub_image['hash'],
                        'name': product_name, # 카드 제목을 제품명으로 통일
                        'description': card_name, # 설명을 파일명(예: 1, 2, detail)으로
                        'call_to_action': {'type': 'LEARN_MORE'}
                        # link는 아래에서 일괄 할당
                    })
            else:
                # 단일 이미지 업로드
                image = account.create_ad_image(params={'filename': os.path.join(IMAGE_FOLDER, task_files[0])})
                image_hash = image['hash']

            # 5-3. 제품 링크 확인 (없으면 사용자에게 입력받아 파일에 추가)
            if product_name not in product_links:
                print(f"\n🔗 '{product_name}' 제품의 상세 페이지 링크를 입력해주세요.")
                user_link = input("   👉 링크: ").strip()
                if not user_link:
                    user_link = 'https://eeldance.co.kr' # 기본값
                    print("   ⚠️ 링크가 입력되지 않아 기본값(메인)으로 설정합니다.")
                product_links[product_name] = user_link
                
                # 새로 입력된 링크를 CSV 파일에 추가합니다.
                with open(LINKS_FILE, 'a', newline='', encoding='utf-8-sig') as f:
                    writer = csv.writer(f)
                    writer.writerow([product_name, user_link])
            
            base_link = product_links[product_name]

            # 캐러셀 카드에 링크 할당
            if is_carousel:
                for card in child_attachments:
                    card['link'] = base_link

            # 5-4. UTM 파라미터 준비 (AdCreative의 url_tags 필드 사용)
            utm_params = {
                'utm_source': 'facebook',
                'utm_medium': 'paid',
                'utm_campaign': campaign_id, # [수정] 캠페인 이름 대신 ID 사용
                'utm_content': ad_name       # [수정] 광고 이름 그대로 사용
            }
            url_tags = urllib.parse.urlencode(utm_params)

            # 소재 데이터 구성
            link_data = {
                'link': base_link,
                'message': 'EEL BALLET ESSENTIAL',
                'name': '2026 COLLECTION',
                'call_to_action': {'type': 'LEARN_MORE'}
            }

            if is_carousel:
                link_data['child_attachments'] = child_attachments
                link_data['multi_share_optimized'] = True
            else:
                link_data['image_hash'] = image_hash

            # 5-5. 광고 소재(Creative) 생성
            creative_params = {
                'name': f'Creative_{ad_name}', # [수정] ad_name에 이미 제품명이 포함되어 있으므로 중복 제거
                'url_tags': url_tags,
                'object_story_spec': {
                    'page_id': my_page_id,
                    'instagram_user_id': my_instagram_id,                    
                    'link_data': link_data
                },
                # 음악 자동 추가 기능
                'asset_feed_spec': {
                    'audios': [{'type': 'random'}]
                },
                # Advantage+ Creative 최적화 기능 활성화
                'degrees_of_freedom_spec': {
                    'creative_features_spec': {
                        'image_touchups': {'enroll_status': 'OPT_IN'},          # 시각적 보정
                        'image_templates': {'enroll_status': 'OPT_IN'},         # 오버레이
                        'text_optimizations': {'enroll_status': 'OPT_IN'},      # 문구 개선
                        'inline_comment': {'enroll_status': 'OPT_IN'},          # 관련성 높은 댓글
                        'enhance_cta': {'enroll_status': 'OPT_IN'},             # CTA 개선
                        'image_brightness_and_contrast': {'enroll_status': 'OPT_IN'}, # 밝기 및 대비 조정
                        'image_uncrop': {'enroll_status': 'OPT_IN'},            # 이미지 확장
                        'text_translation': {'enroll_status': 'OPT_IN'},        # 문구 번역
                        'reveal_details_over_time': {'enroll_status': 'OPT_IN'} # 단계별 상세 정보 노출
                    }
                }
            }
            
            print(f"   📸 소재 생성 중...")
            creative = None
            # 일시적인 API 오류에 대비하여 최대 3회 재시도합니다.
            for attempt in range(3):
                try:
                    creative = account.create_ad_creative(params=creative_params)
                    break # 성공 시 루프 탈출
                except FacebookRequestError as e_creative:
                    # 1. 앱이 개발 모드인 경우 (재시도 불필요)
                    if e_creative.api_error_subcode() == 1885183:
                        print(f"\n🚨 [치명적 오류] 앱이 '개발 모드' 상태입니다.")
                        print("   👉 해결 방법: developers.facebook.com > 앱 설정 > '앱 모드'를 '라이브(Live)'로 변경하세요.")
                        print("   (개발 모드에서는 실제 광고 소재를 생성할 수 없습니다.)")
                        raise e_creative
                    
                    # 그 외 다른 API 오류는 재시도합니다.
                    if attempt < 2:
                        print(f"   ⚠️ 일시적 API 오류(Code: {e_creative.api_error_code()}) 발생. 5초 후 재시도합니다... ({attempt+1}/3)")
                        time.sleep(5)
                    else:
                        raise e_creative # 3번 다 실패하면 에러 발생

            resources_for_current_file.append(creative)
            creative_id = creative['id']

            # 5-6. 최종 광고(Ad) 생성
            ad = account.create_ad(params={
                'name': ad_name, # [수정] ad_name 변수 자체가 이제 전체 이름임
                'adset_id': adset_id,
                'creative': {'creative_id': creative_id},
                'status': 'PAUSED',
            })
            resources_for_current_file.append(ad)
            
            # --- 모든 API 작업 성공 시 후처리 ---

            # 처리 완료된 이미지들을 ./processed_images/{제품명}/ 폴더로 이동
            try:
                product_folder_path = os.path.join(PROCESSED_FOLDER, product_name)
                os.makedirs(product_folder_path, exist_ok=True)

                for f in task_files:
                    src_path = os.path.join(IMAGE_FOLDER, f)
                    dest_path = os.path.join(product_folder_path, f)
                    shutil.move(src_path, dest_path)
                print(f"   📂 이미지 {len(task_files)}장을 '{product_folder_path}' 폴더로 이동했습니다.")
            except Exception as move_e:
                print(f"   ⚠️ 이미지 이동 중 오류 발생: {move_e}")
                # 이미지 이동 실패는 치명적이지 않으므로 계속 진행

            # 성공 로그를 기록합니다. (이어하기 기능에 사용)
            log_success(run_id, ad['id'], product_name, ad_name)
            print(f"   ✅ 광고 생성 성공!")

            # API 속도 제한을 피하기 위해 잠시 대기합니다.
            time.sleep(2) # 2초 대기

        except Exception as e:
            print(f"\n❌ '{task_key}' 처리 중 에러 발생: {e}")
            print("   🔄 해당 파일에 대한 변경사항을 롤백합니다...")
            for obj in reversed(resources_for_current_file):
                try:
                    obj.api_delete()
                    print(f"      🗑️ 삭제됨: {obj.__class__.__name__} (ID: {obj.get('id')})")
                except Exception as del_e:
                    print(f"      ⚠️ 객체 삭제 실패 (ID: {obj.get('id')}): {del_e}")
            print("   롤백 완료. 다음 파일로 넘어갑니다.")

except KeyboardInterrupt:
    print("\n\n🛑 사용자에 의해 작업이 강제 중단되었습니다.")
    if resources_for_current_file:
        print("   🔄 현재 진행 중이던 작업에 대한 롤백 시작...")
        for obj in reversed(resources_for_current_file):
            try:
                obj.api_delete()
                print(f"      🗑️ 삭제됨: {obj.__class__.__name__} (ID: {obj.get('id')})")
            except Exception as del_e:
                print(f"      ⚠️ 객체 삭제 실패 (ID: {obj.get('id')}): {del_e}")
    exit()

print("\n🎉 모든 작업이 완료되었습니다! 광고 관리자에서 확인하세요.")