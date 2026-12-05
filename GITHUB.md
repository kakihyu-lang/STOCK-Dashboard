# 폰에서 보기: GitHub 설정 (한 번만)
1. github.com 가입/로그인 → 우측 상단 + → New repository. 이름은 알아보기 어려운 긴 이름(예: mb-k3x9q2), **Public**, README 체크 해제 → Create.
2. 만들어진 화면에서 "uploading an existing file" 클릭 → 이 폴더 안의 파일 전체를 끌어다 놓기
   (run*.bat, setup/remove/auto bat, *_cache.json 은 올려도 되지만 불필요) → Commit changes.
3. **중요**: 점(.)으로 시작하는 `.github` 폴더는 끌어다 놓기가 안 될 수 있습니다.
   Add file → Create new file → 이름칸에 `.github/workflows/update.yml` 입력 → 폴더의 `update.yml` 내용 붙여넣기 → Commit.
4. Settings → Secrets and variables → Actions → New repository secret 두 개: `KRX_ID`, `KRX_PW`.
5. Settings → Pages → Build and deployment → Source: **GitHub Actions**.
6. Actions 탭 → update-market-board → Run workflow. 3~10분 후 Pages 주소(https://아이디.github.io/저장소이름/)가 생깁니다. 폰에서 열고 홈 화면에 추가.
이후 평일 08:00 / 11:00 / 18:00(한국시간)에 자동 갱신됩니다. (GitHub 사정으로 몇 분~수십 분 늦을 수 있음)
