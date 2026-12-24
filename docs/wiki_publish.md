# 위키 올리기

GitHub 위키는 저장소와 따로 관리된다. 문서는 `docs/`에서만 고치고, 위키 페이지는 `scripts/ops/build_wiki.py`로 만든다.

## 1. 위키 켜기 (처음 한 번, 저장소 관리자)

**비공개 저장소의 위키는 유료 요금제(Pro, Team, Enterprise)에서만 된다.** 무료 조직이면 셋 중 하나를 고른다.

| 방법 | 좋은 점 | 살필 것 |
|---|---|---|
| **위키 없이 [문서 첫 페이지](wiki/Home.md)를 쓴다 (권장)** | 지금 바로 되고 내용이 같다 | 위키 탭은 비어 있다 |
| 조직을 GitHub Team으로 올린다 | 비공개를 지킨다 | 사람 수만큼 요금이 나온다 |
| 저장소를 공개로 바꾼다 | 무료다 | 코드, 이슈, 영상이 모두에게 보인다. 팀이 함께 정한다 |

켜는 순서:

1. 저장소의 **Settings → General → Features**에서 **Wikis**를 켠다.
2. **Wiki** 탭에서 **Create the first page**를 누르고 아무 글이나 저장한다. 첫 페이지가 있어야 아래의 받기가 된다.

## 2. 자동으로 갱신된다

`main`의 `docs/`가 바뀌면 GitHub Actions([`wiki.yml`](../.github/workflows/wiki.yml))가 위키를 다시 만들어 올린다. 바로 돌리려면 저장소의 **Actions → 위키 갱신 → Run workflow**를 누른다.

- **위키에서 직접 고치지 않는다.** 다음 갱신 때 덮이고, 위키에서 새로 만든 페이지는 지워진다.
- 새 문서를 위키에 넣으려면 `scripts/ops/build_wiki.py`의 `GROUPS`에 한 줄을 더한다.
- `Checkout wiki`에서 실패하면 위키가 꺼져 있거나 첫 페이지가 없는 것이다. 1절을 한다.

## 3. 손으로 올리기

Actions를 쓸 수 없을 때만 한다. 저장소 폴더에서 차례로 실행한다.

```bash
git clone https://github.com/Codyssey-three-channel/A7-1-warehouse-safety.wiki.git ../a7-1-wiki
```

```bash
python3 scripts/ops/build_wiki.py --repo Codyssey-three-channel/A7-1-warehouse-safety --output ../a7-1-wiki
```

```bash
git -C ../a7-1-wiki add -A && git -C ../a7-1-wiki commit -m "문서 갱신" && git -C ../a7-1-wiki push
```

다음부터는 둘째와 셋째만 다시 한다.
