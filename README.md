# EEL Marketing System

Facebook & Instagram 광고 자동화 및 성과 분석 대시보드 시스템입니다.

## 📌 주요 기능

1.  **광고 자동 업로드 (`modules/uploader.py`)**
    *   이미지 파일명을 파싱하여 자동으로 캠페인, 광고 세트, 광고 소재를 생성합니다.
    *   단일 이미지 및 캐러셀(슬라이드) 광고 형식을 지원합니다.
    *   업로드가 완료된 이미지는 자동으로 분류하여 보관 폴더로 이동됩니다.
    *   UTM 파라미터를 자동으로 생성하여 성과 추적을 돕습니다.

2.  **성과 분석 대시보드 (`app.py`)**
    *   Facebook Marketing API를 연동하여 실시간 성과(ROAS, CTR, CVR 등)를 분석합니다.
    *   상품별 포트폴리오 매트릭스, 주별 트렌드, 피로도 분석 등을 웹 대시보드로 시각화합니다.

3.  **롤백 시스템 (`rollback.py`)**
    *   최근 실행한 작업을 취소하고, 생성된 광고를 삭제하며 이미지를 원상복구합니다.

## 🛠 설치 및 설정

### 1. 필수 요구 사항
*   Python 3.8 이상
*   Facebook Developer 계정 및 앱 (Marketing API 권한 필요)

### 2. 패키지 설치
```bash
pip install flask facebook_business python-dotenv
```

### 3. 환경 변수 설정 (`.env`)
프로젝트 루트 경로에 `.env` 파일을 생성하고 아래 정보를 입력하세요.

```env
FB_ACCESS_TOKEN=your_long_lived_access_token
FB_AD_ACCOUNT_ID=your_ad_account_id_numbers_only
FB_PAGE_ID=your_facebook_page_id
FB_INSTAGRAM_ID=your_instagram_account_id
```

## 🚀 사용 방법

### 1. 광고 생성 (Uploader)
1.  `images` 폴더에 광고 이미지를 준비합니다.
    *   **단일 이미지 네이밍 규칙:**
        `{템플릿}_{제품명}_{색상}_{번호}_{비율}.jpg`
        *   예: `tmp1_비기너세트_lp_1_45.jpg`
    *   **캐러셀(슬라이드) 광고 네이밍 규칙:**
        `{템플릿}_{제품명}_{색상}_{번호}_{비율}_{순서}.jpg`
        *   예: `car1_비기너세트_lp_1_45_1.jpg`, `car1_비기너세트_lp_1_45_2.jpg` ...
        *   *주의: 순서를 제외한 앞부분이 동일한 파일끼리 하나의 광고로 묶입니다.*

2.  업로더 스크립트 실행:
    ```bash
    python modules/uploader.py
    ```

### 2. 대시보드 실행 (Dashboard)
웹 브라우저에서 광고 성과를 시각적으로 확인할 수 있습니다.

1.  서버 실행:
    ```bash
    python app.py
    ```
2.  브라우저 접속: http://localhost:5000

### 3. 롤백 (Rollback)
광고 생성 중 오류가 발생하거나 잘못 올린 경우, 작업을 취소하고 이전 상태로 되돌립니다.

```bash
python rollback.py
```

## 📂 폴더 구조

*   `modules/`: 핵심 로직 (업로더, 분석기)
*   `images/`: 업로드 대기 중인 이미지 폴더
*   `processed_images/`: 업로드 완료된 이미지 보관 폴더
*   `data/`: 로그(`upload_log.csv`) 및 데이터 파일
*   `templates/`: (Optional) Flask HTML 템플릿
*   `app.py`: 대시보드 실행 파일
*   `dashboard.html`: 대시보드 UI 파일
*   `rollback.py`: 롤백 실행 파일