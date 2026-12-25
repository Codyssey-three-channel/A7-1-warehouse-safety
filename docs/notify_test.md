# 메일과 메신저 시험하기

알림이 구역 담당자의 메일과 메신저로 가는지 본다. ([이슈 35](https://github.com/Codyssey-three-channel/A7-1-warehouse-safety/issues/35)) 먼저 이 PC의 시험 서버로 보고, 그다음 진짜 메일 서버와 Slack으로 한 번 보낸다.

## 1. 시험 서버로 보기

메일 서버와 메신저를 흉내 낸다. **밖으로는 아무것도 보내지 않는다.** 따로 설치할 것은 없다.

```bash
.venv/bin/python scripts/ops/notify_test_server.py
```

화면에 나온 `export` 줄을 **서버를 켤 창**에 붙여 넣고, 그 창에서 백엔드를 켠다.

```bash
PYTHONPATH=backend .venv/bin/uvicorn app.main:app --port 8000
```

http://127.0.0.1:8025 를 열어 두고, 대시보드에서 시연 시나리오를 누르거나 [실제 카메라](live_cameras.md)로 알림을 낸다. 글이 5초 안에 보인다.

- [ ] 메일의 받는 곳이 그 구역의 **주 담당자**다
- [ ] 제목에 등급이, 내용에 구역과 시각이 있다
- [ ] 메신저에 사진 없이 **글자만** 온다. 다른 것이 붙으면 빨간 글씨로 나온다

메일은 운영과 같이 암호화(STARTTLS)해서 받는다. 암호화하지 않은 메일과 믿지 않는 인증서는 거절된다.

**시험이 끝나면 그 창을 닫는다.** `SSL_CERT_FILE`이 시험용 인증서만 믿게 하므로, 그 창에서는 GPT 같은 다른 서버에 연결되지 않는다.

## 2. 진짜 서버로 보내기

**시험할 때.** 아래가 하나씩 묻고, `.env.notify`에 적은 뒤 바로 한 번 보낸다. 입력한 비밀 값은 화면에 보이지 않는다. **Git과 채팅에 적지 않는다.**

```bash
.venv/bin/python scripts/ops/setup_notify.py
```

| 물어보는 것 | 어디서 얻나 |
|---|---|
| 메신저 웹훅 주소 | 디스코드: 시험할 채널의 **채널 편집 → 연동 → 웹후크 → 새 웹후크 → URL 복사**. Slack: [앱 만들기](https://api.slack.com/apps)에서 **Incoming Webhooks** |
| 메일 서버와 비밀번호 | 아래의 무료 하위 도메인과 Resend, 또는 지메일 앱 비밀번호 |

시험하는 동안에는 모든 메일이 담당자 대신 적은 주소(`SMTP_TEST_TO`)로만 간다. 시연 계정의 주소(`…@local`)는 진짜가 아니기 때문이다. 이 값은 운영에서 듣지 않는다. 다 적었으면 [핸드폰 시험](phone_camera.md#0-명령-하나로-시험하기)이 같은 값을 읽는다.

**무료 하위 도메인으로 보내기.** 집이나 사무실 컴퓨터에 메일 서버를 두면 큰 메일 회사가 스팸으로 막기 쉽다. 그래서 도메인만 우리가 갖고 발송은 맡긴다.

1. [deSEC](https://desec.io)에서 `이름.dedyn.io`를 무료로 받는다.
2. [Resend](https://resend.com)에 그 도메인을 넣고, 나온 기록(TXT, MX)을 deSEC에 적는다. 무료는 하루 100통, 도메인 3개까지다([한도](https://resend.com/docs/knowledge-base/account-quotas-and-limits)).
3. Resend에서 확인이 끝나면 `smtp.resend.com`, `465`, 로그인 이름 `resend`, 비밀번호는 API 키로 보낸다([문서](https://resend.com/docs/send-with-smtp)).

**운영할 때.** 값은 `.env.prod`에만 적는다.

| 설정 | 어디서 얻나 |
|---|---|
| `SLACK_WEBHOOK_URL` | [Slack 앱 만들기](https://api.slack.com/apps)에서 **Incoming Webhooks**를 켜고 시험할 방을 고르면 주소가 나온다 |
| `SMTP_HOST`, `SMTP_PORT` | 지메일은 `smtp.gmail.com`, `587` |
| `SMTP_USER`, `SMTP_FROM` | 보내는 메일 주소 |
| `SMTP_PASSWORD` | 지메일은 2단계 인증을 켠 뒤 만드는 [앱 비밀번호](https://myaccount.google.com/apppasswords). 평소 비밀번호는 쓸 수 없다 |

넣은 값으로 한 번 보낸다. 받을 주소를 띄어 쓰면 여러 명에게 한 번에 간다.

```bash
set -a; source .env.prod; set +a; PYTHONPATH=backend .venv/bin/python scripts/ops/check_notify.py --mail 받을주소 --slack
```

`보냈습니다`가 나오면 메일함(스팸함 포함)과 Slack 방을 본다.

## 3. 확인한 것과 못 한 것

- 시험 서버로 시연 시나리오 3개(UC-01, 04, 06)를 돌려, 정책에 메일이 있는 '우선 확인' 알림은 주 담당자에게 메일이 가고 메신저에는 글자만 가는 것을 확인했다(2026-12-24).
- **진짜 메일 서버와 Slack으로는 아직 보내지 않았다.**
