# ai-composer

누끼 따진 상품 이미지를 배경에 자연스럽게 합성하는 툴.
Photoroom API가 배치·크기·그림자·조명을 자동으로 처리한다.

---

## 한 줄 요약

```
소스 폴더 안의 모든 01.png  →  Photoroom API  →  같은 폴더에 00.png로 저장
```

---

## 폴더 구조

```
ai-composer/
├── bg/                  ← 배경 이미지를 여기에 넣음 (카테고리별로 1개씩)
│   ├── bag.png
│   └── shoes.png
├── main.py              ← 실행 파일 (GUI + 처리 로직 전부 여기)
├── requirements.txt
├── 설치.bat
├── 실행.bat
└── .api_key             ← API Key 자동 저장 (git에 올리면 안 됨)
```

소스 이미지(누끼 PNG)는 이 프로젝트 안에 있지 않다.
`product-info-crawler`가 생성한 `Desktop/Brand_Product_Images/` 폴더를 소스로 지정한다.

---

## 입출력 규칙

- **입력**: 소스 폴더를 재귀 탐색해서 `01.png` 파일만 처리
- **출력**: 각 `01.png`와 **같은 폴더**에 `00.png`로 저장

```
Brand_Product_Images/
└── lv/
    └── M46990/
        ├── original/
        │   └── 01.jpg      ← 원본 다운로드 (product-info-crawler 생성)
        ├── 01.png           ← 누끼 딴 사진 (product-info-crawler 생성)  ← 입력
        └── 00.png           ← 배경 합성 결과                            ← 출력
```

### 소스 폴더를 어떻게 지정하느냐에 따라 처리 범위가 달라진다

| 소스 폴더로 지정 | 처리되는 범위 |
|---|---|
| `Brand_Product_Images/` | 전 브랜드 전 상품 |
| `Brand_Product_Images/lv/` | LV 상품 전체 |
| `Brand_Product_Images/lv/M46990/` | 해당 상품 1개만 |

---

## 배경 이미지 관리

`bg/` 폴더에 카테고리별로 배경을 1개씩 넣는다.
파일명은 자유롭게 지으면 되고, 실행 시 드롭다운에서 선택한다.

```
bg/
├── bag.png       ← 가방 촬영용 배경
├── shoes.png     ← 신발 촬영용 배경
└── wallet.png    ← 지갑·소가죽 촬영용 배경
```

배경은 PNG/JPG/JPEG 모두 가능. 정방형에 가까울수록 좋다.

---

## 합성 방식 (Photoroom API)

코드에서 수동으로 배치/크기를 계산하는 로직은 없다.
`01.png`(상품)와 선택한 배경 이미지를 그대로 Photoroom API에 전송하면,
Photoroom이 아래 작업을 자동으로 처리한다:

- 상품 크기·위치 자동 결정 (`padding: 0.08` — 여백 8%)
- AI 소프트 그림자 생성 (`shadow.mode: ai.soft`)
- 배경을 1024×1024로 채우기 (`background.scaling: fill`)
- 조명·색감을 배경에 맞게 자연스럽게 보정
- 출력 크기 1024×1024 PNG

API 문서: https://www.photoroom.com/api  
`padding` 값을 조절하면 상품이 화면에서 차지하는 비율을 바꿀 수 있다. (0.0 = 꽉 참, 0.2 = 작게)

---

## 설치 및 실행

```bash
# 1. 설치 (최초 1회)
설치.bat

# 2. 실행
실행.bat
```

또는 직접:
```bash
pip install -r requirements.txt
python main.py
```

### 필요한 것

- Python 3.10+
- Photoroom API Key (https://www.photoroom.com/api 에서 발급)
- `bg/` 폴더에 배경 이미지 최소 1개

API Key는 처음 입력하면 `.api_key` 파일에 자동 저장된다. 다음 실행부터는 자동으로 불러온다.

---

## 의존성

```
pillow    — 이미지 저장
requests  — Photoroom API HTTP 호출
tkinter   — GUI (Python 내장, 별도 설치 불필요)
```

---

## 코드 구조 (main.py)

모든 로직이 `main.py` 한 파일에 있다.

| 함수/클래스 | 역할 |
|---|---|
| `find_targets(root)` | 소스 폴더를 재귀 탐색해 `01.png` 경로 목록 반환 |
| `call_photoroom(product, bg, api_key)` | Photoroom API 호출, 결과 Image 반환 |
| `run_batch(...)` | 전체 처리 루프, 별도 스레드에서 실행 |
| `App` | tkinter GUI 클래스 |

`run_batch`는 GUI 스레드와 분리해서 실행되고, `on_progress` / `on_status` / `on_done` 콜백으로 진행 상황을 GUI에 전달한다.
