# Video to Lottie

Semi-automatic pipeline for turning a short cartoon-style video into Lottie-ready state assets, review artifacts, and a draft uploadable Lottie package.

## English Summary

`video-to-lottie` is intentionally not a generic "video to perfect Lottie" converter.

It is optimized for:

- short MP4 clips
- flat, cartoon-like characters
- mostly static or uniform backgrounds
- small expression, silhouette, or pose changes

The pipeline does this:

- extract frames
- deduplicate them into core states
- remove background with a shared background model first
- normalize alignment and scale
- vectorize each state into a simplified SVG
- generate a `manifest.json` plus review previews
- generate a draft uploadable `draft_animation.json` and `draft_animation.lottie`

Quick start:

```bash
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/video-to-lottie run input.mp4 --output output --fps 10
```

Optional segmentation fallback:

```bash
.venv/bin/pip install -e ".[segmentation]"
```

For detailed usage, see the Korean guide below.

---

## 한국어 가이드

### 1. 프로젝트 소개

이 프로젝트는 짧은 캐릭터 비디오를 바로 "완성형 벡터 Lottie"로 바꾸기보다는, 실제 작업에 바로 쓸 수 있는 `Lottie-ready assets`를 안정적으로 뽑아내는 데 초점을 둡니다.

즉, 목표는 다음 두 가지입니다.

- 사람이 After Effects, Lottie Creator, LottieFiles 등에서 이어서 편집하기 좋은 상태 자산을 자동 정리한다.
- 필요하면 업로드 가능한 초안 Lottie 파일(`.json`, `.lottie`)도 함께 만든다.

### 2. 어떤 입력에 잘 맞는가

이 파이프라인은 아래 같은 입력에서 가장 잘 동작합니다.

- 단순한 만화풍 캐릭터 영상
- 배경이 고정되어 있거나 거의 변하지 않는 영상
- 표정 변화나 작은 포즈 변화가 핵심인 영상
- 실사보다는 평면적인 색면 위주의 캐릭터

반대로 아래 경우에는 품질이 떨어질 수 있습니다.

- 복잡한 실사 배경
- 카메라가 계속 움직이는 영상
- 머리카락, 털, 연기, 반투명 효과가 많은 영상
- 프레임마다 외곽선이 크게 변하는 영상

### 3. 전체 파이프라인이 하는 일

전체 `run` 명령은 아래 순서로 동작합니다.

1. 비디오에서 프레임 추출
2. 시각적으로 거의 같은 프레임을 묶어서 핵심 상태만 선택
3. 선택된 상태에서 배경 제거
4. 캐릭터 위치와 크기를 정규화
5. 정규화된 PNG를 SVG로 단순화 벡터화
6. 상태 메타데이터를 `manifest.json`으로 정리
7. 브라우저에서 확인할 수 있는 `preview.html` 생성
8. 업로드 가능한 초안 `draft_animation.json`, `draft_animation.lottie` 생성

### 4. 설치 방법

필수 조건:

- Python 3.11 이상
- `ffmpeg`
- `ffprobe`

설치:

```bash
python3 -m venv .venv
.venv/bin/pip install -e .
```

선택 사항:

배경 제거 fallback으로 `rembg`까지 쓰고 싶다면 아래처럼 설치합니다.

```bash
.venv/bin/pip install -e ".[segmentation]"
```

`zsh`에서는 대괄호가 글로브로 해석될 수 있으므로 반드시 따옴표를 붙이는 것을 권장합니다.

### 5. 가장 쉬운 실행 방법

전체 파이프라인 한 번에 실행:

```bash
.venv/bin/video-to-lottie run input.mp4 --output output --fps 10
```

예시:

```bash
.venv/bin/video-to-lottie run /absolute/path/to/video.mp4 --output output --fps 10
```

기본적으로 이 명령은 다음까지 모두 생성합니다.

- 상태별 PNG/SVG 자산
- `manifest.json`
- `preview.html`
- `draft_animation.json`
- `draft_animation.lottie`

### 6. 단계별 실행 방법

필요하면 각 단계를 분리해서 실행할 수 있습니다.

```bash
.venv/bin/video-to-lottie extract input.mp4 --output output --fps 10
.venv/bin/video-to-lottie select --output output
.venv/bin/video-to-lottie remove-bg --output output
.venv/bin/video-to-lottie normalize --output output
.venv/bin/video-to-lottie vectorize --output output
.venv/bin/video-to-lottie manifest --output output
.venv/bin/video-to-lottie preview --output output
.venv/bin/video-to-lottie draft --output output
```

이 방식은 특정 단계만 다시 돌리고 싶을 때 유용합니다.

예를 들어:

- 마스크 품질만 다시 확인하고 싶을 때는 `remove-bg`
- 프리뷰만 다시 생성하고 싶을 때는 `preview`
- 업로드용 초안 Lottie만 다시 만들고 싶을 때는 `draft`

### 7. 결과물 구조

기본 출력 구조는 다음과 같습니다.

```text
output/
  frames/
  selected/
  contact_sheets/
  masks/
  cutouts/
  normalized/
  svg/
  previews/
  drafts/
  logs/
  manifest.json
```

각 폴더 설명:

- `frames/`
  추출된 전체 프레임 이미지

- `selected/`
  핵심 상태로 뽑힌 원본 프레임

- `masks/`
  상태별 바이너리 마스크

- `cutouts/`
  배경 제거된 RGBA PNG

- `normalized/`
  위치/크기가 정렬된 상태 PNG

- `svg/`
  단순화된 상태별 SVG

- `previews/`
  상태별 QA 오버레이 이미지와 `preview.html`

- `drafts/`
  업로드 가능한 초안 Lottie 파일
  - `draft_animation.json`
  - `draft_animation.lottie`

- `logs/`
  각 단계의 중간 메타데이터

- `manifest.json`
  전체 상태 요약, 파일 경로, 타임라인, 선택 근거 등을 담는 최종 메타데이터

### 8. 어떤 파일을 먼저 보면 되는가

실행 후 가장 먼저 보면 좋은 파일은 아래입니다.

- `output/manifest.json`
- `output/previews/preview.html`
- `output/drafts/draft_animation.lottie`

용도별 추천:

- 상태가 잘 뽑혔는지 확인: `preview.html`
- 후처리용 자산 확인: `normalized/`, `svg/`
- 업로드 시도: `draft_animation.lottie`

### 9. 배경 제거 방식

이 프로젝트는 프레임마다 독립적으로 인물 matting을 돌리는 방식이 아닙니다.

대신:

1. 선택된 상태들에서 공통 배경 모델을 먼저 추정
2. 색상 거리 기반 마스킹으로 안정적인 기본 마스크 생성
3. 품질이 낮을 때만 GrabCut 또는 선택적 `rembg` fallback 사용

이 방식의 장점:

- 프레임마다 가장자리가 들쭉날쭉해지는 문제 감소
- 외곽선 두께가 흔들리는 문제 감소
- 벡터화 전 단계에서 더 안정적인 silhouette 확보

### 10. preview.html 설명

`preview.html`에는 두 가지 재생 모드가 있습니다.

- `Original timing`
  원본 비디오에서 추출한 상태 전환 시점을 기준으로 재생

- `Loop core states`
  핵심 상태들만 일정한 dwell 간격으로 반복 재생

따라서:

- 원본 느낌을 보고 싶을 때는 `Original timing`
- 상태 자산 QA를 하고 싶을 때는 `Loop core states`

### 11. draft Lottie 설명

생성되는 초안 Lottie는 현재 `image-layer based`입니다.

즉:

- `normalized PNG` 상태들을 타임라인에 맞춰 on/off 하는 형태
- 업로드 가능한 초안으로는 유용함
- 하지만 최종 고품질 벡터 Lottie라고 보기는 어려움

권장 업로드 순서:

1. 먼저 `output/drafts/draft_animation.lottie` 업로드
2. 필요하면 `output/drafts/draft_animation.json`도 테스트

보통 `.lottie`가 더 안정적입니다.

- 자산이 한 파일에 같이 묶임
- 업로드/공유가 편함
- JSON 단독 업로드보다 누락 가능성이 낮음

### 12. 자주 쓰는 옵션

- `--fps`
  프레임 추출 빈도. 기본값은 `10`

- `--phash-threshold`, `--ssim-threshold`, `--edge-threshold`
  상태 선택 민감도 조정

- `--bg-border-ratio`, `--bg-threshold-scale`
  배경 제거 민감도 조정

- `--padding`, `--target-height`
  정규화 캔버스 크기와 스케일 기준 조정

- `--max-colors`, `--simplify`
  SVG 단순화 정도 조정

- `--skip-preview`
  `preview.html` 생성 생략

- `--skip-draft`
  draft Lottie 생성 생략

### 13. 품질을 더 좋게 만드는 팁

- 원본 영상이 단순할수록 결과가 좋아집니다.
- 원본 타이밍을 더 정밀하게 반영하고 싶다면 `--fps`를 조금 더 높여 보세요.
- SVG path 수가 너무 많다면 `--simplify`를 키우거나 `--max-colors`를 줄여 보세요.
- 상태가 너무 많이 나뉘면 선택 threshold를 더 보수적으로 조정해 보세요.

### 14. Git에 올릴 때 참고

이 저장소는 `.gitignore`에 아래를 기본적으로 제외하도록 설정했습니다.

- `.venv/`
- `output/`
- `demo_output/`
- `tmp_demo_frames/`
- 로컬 테스트용 비디오 파일
- 일반적인 대용량 비디오 확장자

즉, Git에는 보통 아래만 올리면 됩니다.

- `video_to_lottie/`
- `pyproject.toml`
- `README.md`
- `.gitignore`

### 15. 현재 한계

- 완전 자동 고품질 벡터 Lottie 생성기는 아닙니다.
- 생성되는 draft Lottie는 이미지 기반 초안입니다.
- 복잡한 실사 배경, 모션 블러, 반투명 효과에는 취약할 수 있습니다.
- SVG는 "깨끗하고 적은 path"를 우선하기 때문에 세부 묘사는 일부 단순화됩니다.

### 16. 추천 워크플로우

실전에서는 아래 순서를 추천합니다.

1. `run`으로 전체 산출물 생성
2. `preview.html`에서 상태와 타이밍 확인
3. `svg/`와 `normalized/`에서 품질 확인
4. 필요하면 threshold나 `--fps` 조정 후 재실행
5. `draft_animation.lottie`를 LottieFiles에 업로드하거나
6. SVG/PNG 상태 자산을 After Effects 또는 Lottie Creator에서 최종 정리
