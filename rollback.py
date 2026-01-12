import os
import csv
import shutil
import time
import unicodedata
from collections import OrderedDict
from dotenv import load_dotenv
from facebook_business.api import FacebookAdsApi
from facebook_business.adobjects.ad import Ad
from facebook_business.exceptions import FacebookRequestError

# .env 파일의 환경 변수를 로드합니다.
load_dotenv() # .env 파일은 프로젝트 루트에 있어야 합니다.

# --- 설정 ---
LOG_FILE = './data/upload_log.csv'
PROCESSED_IMAGES_DIR = './processed_images'
IMAGES_DIR = './images'
# ---

def get_runs_from_log():
    """upload_log.csv에서 실행 기록을 읽어 그룹화하여 반환합니다."""
    if not os.path.exists(LOG_FILE):
        print(f"❌ 로그 파일 '{LOG_FILE}'을(를) 찾을 수 없습니다.")
        return None
    
    runs = {}
    try:
        with open(LOG_FILE, 'r', encoding='utf-8-sig') as f:
            # 파일이 비어있는지 확인
            if os.path.getsize(LOG_FILE) == 0:
                return None
            reader = csv.DictReader(f)
            for row in reader: # 표준화된 열 이름 사용
                run_id = row.get('run_id')
                if not run_id:
                    continue # Run ID가 없는 행은 건너뜁니다.
                if run_id not in runs:
                    runs[run_id] = []
                runs[run_id].append(row)
    except (Exception, csv.Error) as e:
        print(f"❌ 로그 파일 읽기 중 오류 발생: {e}")
        return None

    # 실행 ID(시간순)를 기준으로 내림차순 정렬
    sorted_runs = OrderedDict(sorted(runs.items(), key=lambda item: item[0], reverse=True))
    return sorted_runs

def main():
    """메인 롤백 로직을 실행합니다."""
    # 1. API 연결
    try:
        my_access_token = os.getenv('FB_ACCESS_TOKEN')
        if not my_access_token:
            print("❌ 환경 변수 'FB_ACCESS_TOKEN'이 설정되지 않았습니다. .env 파일을 확인해주세요.")
            exit()
        FacebookAdsApi.init(access_token=my_access_token)
        print("✅ Facebook API 연결 성공")
    except Exception as e:
        print(f"❌ API 연결 실패: {e}")
        exit()

    # 2. 로그 파일에서 실행 기록 가져오기
    runs = get_runs_from_log()
    if not runs:
        print("롤백할 실행 기록이 없습니다.")
        return

    run_keys = list(runs.keys())

    # 3. 사용자에게 롤백할 실행 선택 요청
    print("\n--- 롤백 가능한 실행 목록 ---")
    for i, run_id in enumerate(run_keys):
        ad_count = len(runs[run_id])
        print(f"  [{i+1}] {run_id} (광고 {ad_count}개)")
    print("---------------------------\n")

    try:
        user_input = input("롤백할 최근 실행 갯수를 입력하세요 (예: 1은 가장 최근 실행, 'all'은 전체). 'n' 입력 시 종료: ").strip().lower()
        if user_input == 'n':
            print("🚫 작업을 취소했습니다.")
            return
        
        if user_input == 'all':
            num_to_rollback = len(run_keys)
        else:
            num_to_rollback = int(user_input)

        if num_to_rollback <= 0 or num_to_rollback > len(run_keys):
            print("❌ 잘못된 숫자입니다. 목록에 있는 숫자 범위 내에서 입력해주세요.")
            return
    except ValueError:
        print("❌ 숫자 또는 'all'을 입력해야 합니다.")
        return

    # 4. 롤백 대상 확정 및 확인
    runs_to_rollback_ids = run_keys[:num_to_rollback]
    ads_to_delete = []
    for run_id in runs_to_rollback_ids:
        ads_to_delete.extend(runs[run_id])
    
    total_ads = len(ads_to_delete)
    if total_ads == 0:
        print("롤백할 광고가 없습니다.")
        return

    print(f"\n⚠️ 다음 {len(runs_to_rollback_ids)}개의 실행에 포함된 총 {total_ads}개의 광고를 삭제하고 관련 이미지를 복원합니다.")
    for run_id in runs_to_rollback_ids:
        print(f"  - {run_id}")
    
    confirm = input("정말로 진행하시겠습니까? 이 작업은 되돌릴 수 없습니다. (y/n): ").strip().lower()
    if confirm != 'y':
        print("🚫 작업을 취소했습니다.")
        return

    # 5. 롤백 실행
    print("\n🚀 롤백을 시작합니다...")
    
    # 롤백 대상 광고 삭제 및 이미지 복원
    for ad_info in ads_to_delete:
        ad_id = ad_info.get('ad_id') # 표준화된 열 이름 사용
        target_name = ad_info.get('ad_name') # [수정] file_name 대신 ad_name 사용
        product_name = ad_info.get('product_name') # 표준화된 열 이름 사용

        # 광고 삭제
        if ad_id:
            try:
                Ad(ad_id).api_delete()
                print(f"  🗑️  광고 삭제 성공: {ad_id}")
            except FacebookRequestError as e:
                # 이미 삭제된 경우 (오류 코드 100, subcode 33) 또는 권한 문제 등
                if e.api_error_code() == 100:
                     print(f"  ℹ️  광고가 이미 삭제되었거나 삭제할 수 없습니다: {ad_id}")
                else:
                    print(f"  ❌ 광고 삭제 실패: {ad_id} ({e.api_error_message()})")

        # 이미지 복원
        if target_name and product_name:
            src_dir = os.path.join(PROCESSED_IMAGES_DIR, product_name)
            files_to_restore = []

            if os.path.exists(src_dir):
                # 로그의 파일명(또는 키)을 NFC로 정규화
                target_key_nfc = unicodedata.normalize('NFC', target_name)
                
                for f in os.listdir(src_dir):
                    f_nfc = unicodedata.normalize('NFC', f)
                    f_stem = os.path.splitext(f_nfc)[0] # 확장자 제거한 이름
                    
                    # 1. 단일 파일 일치 (확장자 뗀 이름이 ad_name과 동일)
                    if f_stem == target_key_nfc:
                        files_to_restore.append(f)
                    # 2. 캐러셀 그룹 일치 (키 + '_' 로 시작)
                    elif f_stem.startswith(target_key_nfc + '_'):
                        files_to_restore.append(f)

            for f_name in files_to_restore:
                src_path = os.path.join(src_dir, f_name)
                dest_path = os.path.join(IMAGES_DIR, f_name)
                try:
                    # ./images 폴더가 없으면 생성
                    os.makedirs(IMAGES_DIR, exist_ok=True)
                    shutil.move(src_path, dest_path)
                    print(f"  📂 이미지 복원 성공: {f_name}")
                except Exception as e:
                    print(f"  ❌ 이미지 복원 실패: {f_name} ({e})")
            
            if not files_to_restore:
                # 이미 복원되었거나 파일을 찾을 수 없는 경우
                print(f"  ⚠️ 복원할 이미지를 찾을 수 없습니다 (Key: {target_name})")

    # 6. 로그 파일 업데이트 (롤백된 항목 제거)
    remaining_log_entries = []
    for run_id, entries in runs.items():
        if run_id not in runs_to_rollback_ids:
            remaining_log_entries.extend(entries)

    try:
        # 원본 로그 파일 백업
        backup_log_file = f"{LOG_FILE}.{time.strftime('%Y%m%d%H%M%S')}.bak"
        shutil.copy(LOG_FILE, backup_log_file)
        print(f"\n✅ 원본 로그 파일을 '{backup_log_file}'(으)로 백업했습니다.")

        with open(LOG_FILE, 'w', newline='', encoding='utf-8-sig') as f:
            header = ['run_id', 'ad_id', 'product_name', 'ad_name'] # [수정] file_name 제거
            writer = csv.DictWriter(f, fieldnames=header)
            writer.writeheader()
            if remaining_log_entries:
                writer.writerows(remaining_log_entries)
        print(f"✅ '{LOG_FILE}'을(를) 업데이트했습니다.")

    except Exception as e:
        print(f"\n❌ 로그 파일 업데이트 중 오류 발생: {e}")
        print("수동으로 로그 파일을 확인/수정해야 할 수 있습니다.")

    print("\n🎉 롤백 작업이 완료되었습니다.")

if __name__ == "__main__":
    main()